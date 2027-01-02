"""Unified Wine/Proton prefix resolution, inspection, winetricks/winecfg helpers, and safe reset (E3)."""
from __future__ import annotations

import os
import re
import shutil

from . import fs_safe, library, paths, process, store, system

VERB_RE = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MAX_VERBS = 20

CURATED_PRESETS = (
    {"id": "cjkfonts", "label": "CJK Fonts", "verbs": ["cjkfonts"]},
    {"id": "vcrun2022", "label": "Visual C++ 2022", "verbs": ["vcrun2022"]},
    {"id": "d3dx9", "label": "DirectX 9 / D3DX", "verbs": ["d3dx9"]},
    {"id": "media_codecs", "label": "Media Codecs (LAV + Quartz)", "verbs": ["lavfilters", "quartz"]},
)


def _dir_size_bytes(path: str) -> int:
    total = 0
    if not path or not os.path.isdir(path) or os.path.islink(path):
        return 0
    for root, dirs, files in os.walk(path, followlinks=False):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
        for fn in files:
            full = os.path.join(root, fn)
            try:
                if not os.path.islink(full):
                    total += os.path.getsize(full)
            except OSError:
                continue
    return total


def _resolve_proton_path(raw: str) -> str:
    s = str(raw or "").strip()
    if not s or s.lower() in ("umu", "umu-managed", "default"):
        return ""
    expanded = os.path.expanduser(s)
    if os.path.isdir(expanded) and os.path.isfile(os.path.join(expanded, "proton")):
        return expanded
    for root in system.PROTON_DIRS:
        cand = os.path.join(os.path.expanduser(root), s)
        if os.path.isdir(cand) and os.path.isfile(os.path.join(cand, "proton")):
            return cand
    return ""


def _legacy_exe_slug(game: dict) -> str:
    path = str((game or {}).get("path") or "").strip()
    if not path:
        return ""
    base = os.path.basename(path)
    for ext in (".exe", ".EXE"):
        if base.endswith(ext):
            base = base[:-len(ext)]
            break
    slug = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")
    return slug


def _prefix_in_use(prefix_path: str) -> bool:
    """True when any running process references *prefix_path* via `WINEPREFIX` env."""
    if not prefix_path:
        return False
    target = os.path.normpath(os.path.realpath(prefix_path))
    my_pid = os.getpid()
    try:
        entries = os.listdir("/proc")
    except OSError:
        return False
    for name in entries:
        if not name.isdigit():
            continue
        pid = int(name)
        if pid == my_pid:
            continue
        try:
            with open(f"/proc/{pid}/environ", "rb") as f:
                data = f.read(65536)
        except OSError:
            continue
        for item in data.split(b"\0"):
            if item.startswith(b"WINEPREFIX="):
                raw_val = item[11:].decode("utf-8", errors="ignore").strip()
                if not raw_val:
                    continue
                val_real = os.path.normpath(os.path.realpath(raw_val))
                if val_real == target or val_real.startswith(target + os.sep):
                    return True
    return False


def resolve_prefix(gid: str, game: dict, config: dict | None = None) -> dict:
    """Resolve prefix path, mode, and Proton build using the exact same precedence as proton-migaki.sh.

    Precedence: config.json `prefix` (global custom) > `prefix_mode == "game"` (isolated) > `shared`.
    Preserves legacy isolated prefixes named after `slug(basename(exe))` when `prefixes/<gid>` does not exist.
    """
    cfg = config if isinstance(config, dict) else store.load_config()
    safe_gid = library.sanitize_id(gid, "game")
    cfg_prefix = str(cfg.get("prefix") or "").strip()
    raw_mode = str((game or {}).get("prefix_mode") or "shared").strip()
    default_real = os.path.normpath(os.path.realpath(paths.DEFAULT_PREFIX))
    legacy_used = False

    if cfg_prefix:
        prefix_path = os.path.normpath(os.path.abspath(os.path.expanduser(cfg_prefix)))
        mode = "custom"
        is_custom_global = True
    elif raw_mode == "game":
        # Never let an isolated game collide with the shared `default` prefix.
        iso_name = "game-default" if safe_gid.lower() == "default" else safe_gid
        cand_gid = os.path.normpath(os.path.abspath(os.path.join(paths.PREFIXES_DIR, iso_name)))
        legacy_slug = _legacy_exe_slug(game)
        cand_legacy = (
            os.path.normpath(os.path.abspath(os.path.join(paths.PREFIXES_DIR, legacy_slug)))
            if legacy_slug and legacy_slug.lower() != "default"
            else ""
        )
        if not os.path.isdir(cand_gid) and cand_legacy and os.path.isdir(cand_legacy):
            prefix_path = cand_legacy
            legacy_used = True
        else:
            prefix_path = cand_gid
        mode = "game"
        is_custom_global = False
    else:
        prefix_path = os.path.normpath(os.path.abspath(os.path.join(paths.PREFIXES_DIR, "default")))
        mode = "shared"
        is_custom_global = False

    is_default_prefix = os.path.normpath(os.path.realpath(prefix_path)) == default_real
    game_proton = str((game or {}).get("proton") or "").strip()
    cfg_proton = str(cfg.get("proton") or "").strip()
    raw_proton = game_proton if game_proton else cfg_proton
    resolved_proton = _resolve_proton_path(raw_proton)

    game_wow64 = str((game or {}).get("wow64") or "").strip()
    wow64 = game_wow64 if game_wow64 in ("0", "1") else str(cfg.get("wow64", "1"))

    return {
        "gid": safe_gid,
        "path": prefix_path,
        "mode": mode,
        "is_custom_global": is_custom_global,
        "legacy_exe_prefix": legacy_used,
        "proton_raw": raw_proton,
        "proton_path": resolved_proton,
        "wow64": wow64 == "1",
        "can_reset_mode": (mode == "game" and not is_custom_global and not is_default_prefix),
    }


def inspect_prefix(gid: str, game: dict, config: dict | None = None) -> dict:
    """Return prefix status, disk size, tool availability, and curated winetricks presets."""
    res = resolve_prefix(gid, game, config=config)
    p = res["path"]
    exists = os.path.isdir(p) and not os.path.islink(p)
    size_bytes = _dir_size_bytes(p) if exists else 0
    return {
        "ok": True,
        "gid": res["gid"],
        "path": p,
        "mode": res["mode"],
        "is_custom_global": res["is_custom_global"],
        "exists": exists,
        "size_bytes": size_bytes,
        "proton_path": res["proton_path"],
        "umu_available": bool(shutil.which("umu-run")),
        "winetricks_available": bool(shutil.which("winetricks")),
        "can_reset": bool(res["can_reset_mode"] and exists),
        "presets": [dict(preset) for preset in CURATED_PRESETS],
    }


def validate_winetricks_verbs(verbs: list[str] | tuple[str, ...]) -> list[str]:
    """Validate winetricks verb tokens against strict allowlist regex."""
    cleaned: list[str] = []
    seen: set[str] = set()
    for raw in verbs or []:
        for tok in str(raw or "").split():
            v = tok.strip()
            if not v:
                continue
            if v.startswith("-") or not VERB_RE.fullmatch(v):
                raise ValueError(f"Invalid winetricks verb: {v}")
            if v not in seen:
                seen.add(v)
                cleaned.append(v)
    if not cleaned:
        raise ValueError("Provide at least one winetricks verb.")
    if len(cleaned) > MAX_VERBS:
        raise ValueError(f"Too many winetricks verbs (max {MAX_VERBS}).")
    return cleaned


def build_prefix_tool_cmd(
    gid: str,
    game: dict,
    tool: str,
    verbs: list[str] | None = None,
    config: dict | None = None,
) -> dict:
    """Build argv & env to run `winecfg` or `winetricks` inside the game's resolved prefix via umu-run."""
    tool_name = str(tool or "").strip().lower()
    if tool_name not in ("winecfg", "winetricks"):
        return {"ok": False, "error": f"Unknown prefix tool '{tool}'."}
    umu = shutil.which("umu-run")
    if not umu:
        return {"ok": False, "error": "umu-run not found on PATH."}
    if tool_name == "winetricks":
        if not shutil.which("winetricks"):
            return {"ok": False, "error": "winetricks not found on PATH."}
        try:
            valid_verbs = validate_winetricks_verbs(verbs or [])
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        argv = [umu, "winetricks", "-q", *valid_verbs]
    else:
        argv = [umu, "winecfg"]

    res = resolve_prefix(gid, game, config=config)
    env = {
        "WINEPREFIX": res["path"],
        "GAMEID": res["gid"],
    }
    if res["proton_path"]:
        env["PROTONPATH"] = res["proton_path"]
    if res["wow64"]:
        env["WINEARCH"] = "wow64"
        env["PROTON_USE_WOW64"] = "1"
    return {
        "ok": True,
        "tool": tool_name,
        "prefix": res["path"],
        "mode": res["mode"],
        "argv": argv,
        "env": env,
    }


def reset_prefix(gid: str, game: dict, config: dict | None = None, games: dict | None = None) -> dict:
    """Safely move an isolated per-game prefix to Trash (never resets shared/global prefixes)."""
    res = resolve_prefix(gid, game, config=config)
    if not res["can_reset_mode"]:
        return {
            "ok": False,
            "error": "Only isolated per-game prefixes can be reset.",
        }
    p = res["path"]
    if os.path.normpath(os.path.realpath(p)) == os.path.normpath(os.path.realpath(paths.DEFAULT_PREFIX)):
        return {"ok": False, "error": "Refusing to reset the shared default prefix."}
    if not os.path.isdir(p) or os.path.islink(p):
        return {"ok": False, "error": "Isolated prefix does not exist."}

    # Block reset while any process uses this prefix via WINEPREFIX or matches it/the game.
    if _prefix_in_use(p) or process.find_strays(p):
        return {"ok": False, "error": "Close processes using this prefix before resetting."}
    tok = process.stray_token(game) if isinstance(game, dict) else ""
    if tok and process.find_strays(tok):
        return {"ok": False, "error": "Close the running game before resetting its prefix."}

    all_games = games if isinstance(games, dict) else store.load_games()
    real_p = fs_safe.real_path(p)
    for other_gid, other in all_games.items():
        if other_gid == gid or not isinstance(other, dict):
            continue
        cat = other.get("catalog") if isinstance(other.get("catalog"), dict) else {}
        if str(cat.get("archived") or "0") == "1":
            continue
        other_path = str(other.get("path") or "")
        if other_path and fs_safe.is_same_or_nested(os.path.dirname(other_path), real_p):
            return {
                "ok": False,
                "error": f"Another library entry ('{other.get('name') or other_gid}') still uses this folder.",
            }
    tres = fs_safe.safe_trash_dir(p)
    if not tres.get("ok"):
        return {"ok": False, "error": str(tres.get("error") or "Could not move prefix to Trash.")}
    return {"ok": True, "path": p, "trashed": True, "method": tres.get("method", "")}
