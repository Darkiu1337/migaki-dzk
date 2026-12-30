"""Game version-upgrade detection, save-game migration, and safe old-folder Trash removal."""
from __future__ import annotations

import datetime
import os
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path

from . import catalog_local, detect, library, paths, store

_GENERIC_KEYS = frozenset({
    "game", "data", "bin", "windows", "linux", "mac", "pc", "full", "demo",
    "build", "release", "update", "patch", "version", "setup", "start",
    "launcher", "play", "run", "nw", "unity", "renpy", "rpgmaker",
})
_CH_PART_KEY_RE = re.compile(
    r"(?:[\s._\-]+(?:ch(?:apter)?|ep(?:isode)?|pt|part|vol(?:ume)?|ver(?:sion)?|act|season|s)[\s._\-]*\d+"
    r"(?:[\s._\-]*(?:p|pt|part)[\s._\-]*\d+)?)+$",
    re.IGNORECASE,
)
_NUMERIC_DOT_TAIL_RE = re.compile(r"[\s._\-]*\d{1,4}(?:\.\d{1,4})*[a-z]?$", re.IGNORECASE)
_EMBEDDED_CH_PART_RE = re.compile(
    r"\b(?:ch(?:apter)?|ep(?:isode)?)[\s._\-]*(\d+)(?:[\s._\-]*(?:p|pt|part)[\s._\-]*(\d+))?\b",
    re.IGNORECASE,
)
_LETTER_SUFFIX_RE = re.compile(r"^(\d+(?:\.\d+)*)([a-z])?(?:\b|$)", re.IGNORECASE)
_STAGE_RANK = {
    "alpha": 1,
    "a": 1,
    "wip": 1,
    "preview": 2,
    "beta": 2,
    "b": 2,
    "rc": 3,
    "pre": 3,
    "release": 4,
    "final": 4,
    "gold": 4,
    "full": 4,
    "public": 4,
    "completed": 4,
    "complete": 4,
    "": 4,
}
_RPG_XP_SAVE_RE = re.compile(r"^save.*\.(?:rxdata|rvdata|rvdata2)$", re.IGNORECASE)
_ROOT_SAV_FILE_RE = re.compile(r"^(?:.+\.sav|savedata\.json)$", re.IGNORECASE)
_GENERIC_SAVE_DIRS = ("saves", "Save", "SaveData", "savedata", "save_data", "UserData")
_MAX_GENERIC_SAVE_BYTES = 512 * 1024 * 1024
_MAX_ROOT_SAV_BYTES = 64 * 1024 * 1024
_SYSTEM_FORBIDDEN_DIRS = frozenset({
    "/", "/home", "/tmp", "/usr", "/var", "/opt", "/mnt", "/media", "/etc", "/root", "/boot", "/proc", "/sys",
})


def _compact_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def _parse_rich_version(ver: str) -> tuple[tuple[int, ...], int, int, str] | None:
    """Parse version text into `(numeric_tuple, letter_patch, stage_rank, tail)`.

    Handles:
      - `0.6` < `0.6a` < `0.6b` < `0.7`
      - `v0.3.5` < `v0.3.5.3`
      - `Ch. 5 P3` < `Ch. 6 P1` / `Chapter 5` < `Chapter 6`
      - `0.9 alpha` < `0.9 beta` < `0.9 rc` < `0.9` / `0.9 final`
    """
    raw = str(ver or "").strip()
    if not raw:
        return None
    norm = library.normalize_version(raw)
    if not norm:
        return None

    m = _LETTER_SUFFIX_RE.match(norm)
    nums: tuple[int, ...]
    letter = 0
    rest = ""
    if m:
        parts = [int(p) for p in m.group(1).split(".")]
        while len(parts) > 1 and parts[-1] == 0:
            parts.pop()
        nums = tuple(parts)
        letter = (ord(m.group(2).lower()) - ord("a") + 1) if m.group(2) else 0
        rest = norm[m.end():].strip(" -_.,()")
    else:
        mc = _EMBEDDED_CH_PART_RE.search(raw)
        if not mc:
            return None
        parts = [int(mc.group(1))]
        if mc.group(2):
            parts.append(int(mc.group(2)))
        nums = tuple(parts)
        rest = raw[mc.end():].strip(" -_.,()").lower()

    # Check if rest starts with a secondary part/build number like "p3" or "wip.8648"
    stage_tok = ""
    if rest:
        first_tok = re.split(r"[\s._\-]+", rest, maxsplit=1)[0].lower()
        if first_tok in _STAGE_RANK:
            stage_tok = first_tok
            rest_after = rest[len(first_tok):].strip(" -_.,()")
            rest = rest_after
    stage = _STAGE_RANK.get(stage_tok, 4)

    return nums, letter, stage, rest


def compare_versions(ver_a: str, ver_b: str) -> int | None:
    """Compare two version strings: 1 if `ver_b > ver_a`, -1 if `<`, 0 if `==`, None if incomparable."""
    pa = _parse_rich_version(ver_a)
    pb = _parse_rich_version(ver_b)
    if pa is None or pb is None:
        return None

    na, la, sa, ta = pa
    nb, lb, sb, tb = pb

    # Compare numeric tuples (0.3.5 vs 0.3.5.3 -> shorter padded with 0s).
    maxlen = max(len(na), len(nb))
    na_pad = na + (0,) * (maxlen - len(na))
    nb_pad = nb + (0,) * (maxlen - len(nb))
    if nb_pad > na_pad:
        return 1
    if nb_pad < na_pad:
        return -1

    # Compare single-letter patch suffix (0.6 < 0.6a < 0.6b).
    if lb > la:
        return 1
    if lb < la:
        return -1

    # Compare stage rank (alpha < beta < rc < final/empty).
    if sb > sa:
        return 1
    if sb < sa:
        return -1

    # Compare trailing numeric sub-version if both have one (e.g. wip.8642 vs wip.8648).
    ma = re.match(r"^(\d+(?:\.\d+)*)", ta)
    mb = re.match(r"^(\d+(?:\.\d+)*)", tb)
    if ma and mb:
        ta_nums = tuple(int(x) for x in ma.group(1).split("."))
        tb_nums = tuple(int(x) for x in mb.group(1).split("."))
        ml = max(len(ta_nums), len(tb_nums))
        ta_p = ta_nums + (0,) * (ml - len(ta_nums))
        tb_p = tb_nums + (0,) * (ml - len(tb_nums))
        if tb_p > ta_p:
            return 1
        if tb_p < ta_p:
            return -1

    return 0


def title_keys(text: str) -> set[str]:
    """Extract normalized alphanumeric identity keys for matching game versions."""
    raw = str(text or "").strip()
    if not raw:
        return set()
    keys: set[str] = set()
    cleaned = catalog_local._clean_title(raw)
    variants = [cleaned]
    # Also strip trailing chapter/part/episode/numeric-dot build tokens (for matching only).
    stripped = cleaned
    for _ in range(3):
        prev = stripped
        stripped = _CH_PART_KEY_RE.sub("", stripped).strip(" -_[]()")
        stripped = _NUMERIC_DOT_TAIL_RE.sub("", stripped).strip(" -_[]()")
        if stripped == prev:
            break
    if stripped and stripped != cleaned:
        variants.append(stripped)

    # Also handle raw strings like "mysummerjob-0.6b-pc" or "Dilmur.021.Win"
    raw_stripped = re.sub(r"[\s._\-]+(?:pc|win(?:dows)?|linux|mac|full|demo|eng|ai\s*tl)$", "", raw, flags=re.IGNORECASE)
    raw_stripped = _NUMERIC_DOT_TAIL_RE.sub("", raw_stripped).strip(" -_[]()")
    if raw_stripped:
        variants.append(catalog_local._clean_title(raw_stripped))

    for v in variants:
        k = _compact_key(v)
        if len(k) >= 4 and k not in _GENERIC_KEYS and not k.isdigit():
            keys.add(k)
    return keys


def _dlsite_code_from_text(text: str) -> str:
    m = catalog_local._DLSITE_RE.search(str(text or ""))
    return m.group(1).upper() if m else ""


def _real_path(path: str) -> str:
    if not path:
        return ""
    return os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(path))))


def _is_same_or_nested(a: str, b: str) -> bool:
    """True when resolved path `a` equals `b` or either is an ancestor of the other."""
    ra = _real_path(a)
    rb = _real_path(b)
    if not ra or not rb:
        return False
    try:
        common = os.path.commonpath([ra, rb])
    except ValueError:
        return False
    return common == ra or common == rb


def _folder_for_entry(runner: str, path: str) -> str:
    p = str(path or "").strip()
    if not p:
        return ""
    return detect.game_folder_for(runner or "proton", p)


def _entry_catalog_richness(entry: dict) -> int:
    cat = entry.get("catalog") if isinstance(entry.get("catalog"), dict) else {}
    score = 0
    if cat.get("sources"):
        score += 10 + len(cat.get("sources") or [])
    if str(cat.get("user_status") or "none") != "none":
        score += 5
    if int(cat.get("rating") or 0) > 0:
        score += 3
    if str(cat.get("favorite") or "0") == "1":
        score += 3
    if str(cat.get("notes") or "").strip():
        score += 3
    if str(cat.get("cover") or "").strip():
        score += 2
    if str(cat.get("developer") or "").strip():
        score += 1
    if cat.get("tags"):
        score += 1
    if str(cat.get("synopsis") or "").strip():
        score += 1
    return score


def _entry_version(entry: dict) -> str:
    cat = entry.get("catalog") if isinstance(entry.get("catalog"), dict) else {}
    inst = str(cat.get("installed_version") or "").strip()
    if inst:
        return inst
    path = str(entry.get("path") or "").strip()
    runner = str(entry.get("runner") or "proton")
    name = str(entry.get("name") or "")
    for txt in (os.path.basename(_folder_for_entry(runner, path)), os.path.basename(path), name):
        m = catalog_local._VERSION_RE.search(txt)
        if m:
            tok = m.group(1).strip()
            return tok.capitalize() if tok.lower() in ("final", "gold") else re.sub(
                r"^ver\.?\s*", "v", tok, flags=re.IGNORECASE
            )
    return ""


def entry_identity(gid: str, entry: dict) -> dict:
    """Return provider IDs, DLsite codes, and normalized title keys for an existing game entry."""
    cat = entry.get("catalog") if isinstance(entry.get("catalog"), dict) else {}
    sources = cat.get("sources") if isinstance(cat.get("sources"), list) else []
    provider_ids: set[tuple[str, str]] = set()
    dlsite_codes: set[str] = set()
    keys: set[str] = set()

    for s in sources:
        if not isinstance(s, dict):
            continue
        prov = str(s.get("provider") or "").strip().lower()
        sid = str(s.get("id") or "").strip()
        if prov and sid and prov != "manual":
            provider_ids.add((prov, sid.upper() if prov == "dlsite" else sid))
            if prov == "dlsite":
                dlsite_codes.add(sid.upper())
        keys |= title_keys(str(s.get("title") or ""))

    runner = str(entry.get("runner") or "proton")
    path = str(entry.get("path") or "")
    folder = _folder_for_entry(runner, path)
    folder_base = os.path.basename(folder.rstrip(os.sep)) if folder else ""
    exe_stem = os.path.splitext(os.path.basename(path))[0] if path and path.lower().endswith(".exe") else ""

    for txt in (
        str(entry.get("name") or ""),
        str(cat.get("preferred_title") or ""),
        str(cat.get("original_name") or ""),
        folder_base,
        exe_stem,
    ):
        code = _dlsite_code_from_text(txt)
        if code:
            dlsite_codes.add(code)
            provider_ids.add(("dlsite", code))
        keys |= title_keys(txt)

    return {
        "gid": gid,
        "provider_ids": provider_ids,
        "dlsite_codes": dlsite_codes,
        "title_keys": keys,
    }


def build_library_index(games: dict | None) -> dict:
    """Precompute per-game paths, identities, versions, and inverted lookup maps."""
    records: dict[str, dict] = {}
    by_dlsite: dict[str, list[str]] = {}
    by_provider_id: dict[tuple[str, str], list[str]] = {}
    by_title_key: dict[str, list[str]] = {}
    if not isinstance(games, dict):
        return {
            "records": records,
            "by_dlsite": by_dlsite,
            "by_provider_id": by_provider_id,
            "by_title_key": by_title_key,
        }
    for gid in sorted(games.keys()):
        g = games[gid]
        if not isinstance(g, dict):
            continue
        ep = str(g.get("path") or "").strip()
        er = str(g.get("runner") or "proton")
        ef = _folder_for_entry(er, ep)
        ep_real = _real_path(ep)
        ef_real = _real_path(ef)
        eid = entry_identity(gid, g)
        cat = g.get("catalog") if isinstance(g.get("catalog"), dict) else {}
        archived = str(cat.get("archived") or "0") == "1"
        rec = {
            "gid": gid,
            "game": g,
            "ep": ep,
            "er": er,
            "ef": ef,
            "ep_real": ep_real,
            "ef_real": ef_real,
            "identity": eid,
            "archived": archived,
            "version": _entry_version(g),
            "richness": _entry_catalog_richness(g),
        }
        records[gid] = rec
        for code in eid["dlsite_codes"]:
            by_dlsite.setdefault(code, []).append(gid)
        for pid in eid["provider_ids"]:
            by_provider_id.setdefault(pid, []).append(gid)
        for tk in eid["title_keys"]:
            by_title_key.setdefault(tk, []).append(gid)
    return {
        "records": records,
        "by_dlsite": by_dlsite,
        "by_provider_id": by_provider_id,
        "by_title_key": by_title_key,
    }


def _candidate_identity(
    path: str,
    runner: str,
    name: str = "",
    extra_sources: list[dict] | None = None,
    *,
    local_meta: dict | None = None,
) -> dict:
    det_runner = runner
    engine = ""
    target = path
    if not det_runner and path and os.path.exists(path):
        det_engine, r, _conf, _root, _detail = detect.detect_engine(path)
        engine = det_engine
        if r in ("proton", "rpgmaker", "native"):
            det_runner = r
    if not det_runner:
        det_runner = "proton"

    meta = local_meta if local_meta is not None else catalog_local.detect_local_metadata(path, det_runner, name)
    folder = _folder_for_entry(det_runner, target)
    folder_base = os.path.basename(folder.rstrip(os.sep)) if folder else ""
    tgt_base = os.path.basename(target) if target else ""
    tgt_stem = os.path.splitext(tgt_base)[0] if tgt_base and not os.path.isdir(target) else ""

    provider_ids: set[tuple[str, str]] = set()
    dlsite_codes: set[str] = set()
    if meta.get("dlsite_code"):
        code = str(meta["dlsite_code"]).upper()
        dlsite_codes.add(code)
        provider_ids.add(("dlsite", code))

    keys: set[str] = set()
    for s in (extra_sources or []):
        if not isinstance(s, dict):
            continue
        prov = str(s.get("provider") or "").strip().lower()
        sid = str(s.get("id") or "").strip()
        if prov and sid and prov != "manual":
            provider_ids.add((prov, sid.upper() if prov == "dlsite" else sid))
            if prov == "dlsite":
                dlsite_codes.add(sid.upper())
        keys |= title_keys(str(s.get("title") or ""))

    for txt in (
        meta.get("engine_title") or "",
        meta.get("clean_title") or "",
        meta.get("exe_title") or "",
        name or "",
        folder_base,
        tgt_stem,
    ):
        code = _dlsite_code_from_text(txt)
        if code:
            dlsite_codes.add(code)
            provider_ids.add(("dlsite", code))
        keys |= title_keys(txt)

    return {
        "runner": det_runner,
        "engine": engine,
        "target": target,
        "folder": folder,
        "version": str(meta.get("detected_version") or "").strip(),
        "clean_title": str(meta.get("suggested_query") or meta.get("clean_title") or folder_base or name).strip(),
        "provider_ids": provider_ids,
        "dlsite_codes": dlsite_codes,
        "title_keys": keys,
    }


def _rpgmaker_save_dest(old_rel: str, new_folder: str) -> str:
    if new_folder and os.path.isdir(new_folder):
        try:
            from . import detect as _detect
            wr = _detect.find_rpgmaker_web_root(new_folder)
        except Exception:
            wr = None
        if (wr is not None and wr[2] == "nested") or os.path.isdir(os.path.join(new_folder, "Save")):
            if old_rel.lower() == "save":
                return "Save"
        if os.path.isfile(os.path.join(new_folder, "www", "index.html")) or os.path.isdir(
            os.path.join(new_folder, "www", "data")
        ):
            return os.path.join("www", "save")
        if os.path.isdir(os.path.join(new_folder, "data")) or os.path.isdir(os.path.join(new_folder, "js")):
            return "save"
    return old_rel


def _collect_dir_files(base_dir: str, limit_bytes: int | None = None) -> tuple[list[str], int]:
    files: list[str] = []
    total = 0
    for root, dirs, fnames in os.walk(base_dir):
        dirs.sort()
        for fn in sorted(fnames):
            full = os.path.join(root, fn)
            if not os.path.isfile(full) or os.path.islink(full):
                continue
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            if limit_bytes is not None and total + sz > limit_bytes:
                return [], -1
            rel = os.path.relpath(full, base_dir)
            files.append(rel)
            total += sz
    return files, total


def detect_folder_saves(
    old_folder: str,
    old_runner: str = "",
    new_folder: str = "",
    new_runner: str = "",
) -> dict:
    """Detect in-folder save files inside *old_folder* and map them into *new_folder*."""
    del old_runner, new_runner
    if not old_folder or not os.path.isdir(old_folder):
        return {"total_files": 0, "total_bytes": 0, "locations": [], "summary": ""}

    locations: list[dict] = []
    covered_roots: set[str] = set()
    total_files = 0
    total_bytes = 0

    def _add_dir_location(kind: str, rel_src: str, rel_dst: str, size_limit: int | None = None) -> None:
        nonlocal total_files, total_bytes
        src_dir = os.path.join(old_folder, rel_src)
        if not os.path.isdir(src_dir) or os.path.islink(src_dir):
            return
        real_src = _real_path(src_dir)
        if real_src in covered_roots:
            return
        files, sz = _collect_dir_files(src_dir, limit_bytes=size_limit)
        if sz < 0 or not files:
            return
        covered_roots.add(real_src)
        locations.append({
            "kind": kind,
            "rel_src": rel_src,
            "rel_dst": rel_dst,
            "files": files,
            "count": len(files),
        })
        total_files += len(files)
        total_bytes += sz

    # 1. RPG Maker MV (`www/save`) and MZ (`save` / portable `Save`)
    for rel in (os.path.join("www", "save"), "save", "Save"):
        dst = _rpgmaker_save_dest(rel, new_folder)
        kind = "rpgmaker_mv" if rel == os.path.join("www", "save") else "rpgmaker_mz"
        _add_dir_location(kind, rel, dst)

    # 2. RPG Maker XP/VX/VXAce root-level Save*.rxdata / .rvdata / .rvdata2
    xp_files: list[str] = []
    xp_bytes = 0
    try:
        for fn in sorted(os.listdir(old_folder)):
            if not _RPG_XP_SAVE_RE.match(fn):
                continue
            full = os.path.join(old_folder, fn)
            if os.path.isfile(full) and not os.path.islink(full):
                xp_files.append(fn)
                xp_bytes += os.path.getsize(full)
    except OSError:
        pass
    if xp_files:
        locations.append({
            "kind": "rpgmaker_xp",
            "rel_src": "",
            "rel_dst": "",
            "files": xp_files,
            "count": len(xp_files),
        })
        total_files += len(xp_files)
        total_bytes += xp_bytes

    # 3. Ren'Py in-folder saves (`game/saves`)
    _add_dir_location("renpy", os.path.join("game", "saves"), os.path.join("game", "saves"))

    # 4. Generic save directories (with 512 MiB cap)
    for rel in _GENERIC_SAVE_DIRS:
        _add_dir_location("generic", rel, rel, size_limit=_MAX_GENERIC_SAVE_BYTES)

    # 5. Root-level *.sav / savedata.json files (bounded to 64 MiB total)
    root_sav_files: list[str] = []
    root_sav_bytes = 0
    try:
        for fn in sorted(os.listdir(old_folder)):
            if not _ROOT_SAV_FILE_RE.match(fn):
                continue
            full = os.path.join(old_folder, fn)
            if os.path.isfile(full) and not os.path.islink(full):
                sz = os.path.getsize(full)
                if root_sav_bytes + sz <= _MAX_ROOT_SAV_BYTES:
                    root_sav_files.append(fn)
                    root_sav_bytes += sz
    except OSError:
        pass
    if root_sav_files:
        locations.append({
            "kind": "root_sav",
            "rel_src": "",
            "rel_dst": "",
            "files": root_sav_files,
            "count": len(root_sav_files),
        })
        total_files += len(root_sav_files)
        total_bytes += root_sav_bytes

    summary_parts = []
    for loc in locations:
        if loc["rel_src"]:
            label = loc["rel_src"]
        elif loc["kind"] == "root_sav":
            label = "*.sav"
        else:
            label = "Save*.*"
        n = loc["count"]
        summary_parts.append(f"{label} ({n} {'file' if n == 1 else 'files'})")

    return {
        "total_files": total_files,
        "total_bytes": total_bytes,
        "locations": locations,
        "summary": ", ".join(summary_parts),
    }


def migrate_saves(
    old_folder: str,
    new_folder: str,
    old_runner: str = "",
    new_runner: str = "",
    gid: str = "game",
    backup_root: str | Path | None = None,
) -> dict:
    """Safely copy detected saves from *old_folder* into *new_folder*, backing up collisions."""
    if not old_folder or not os.path.isdir(old_folder):
        return {"ok": False, "error": f"Old folder does not exist: {old_folder}", "copied": 0, "backed_up": 0, "backup_dir": ""}
    if not new_folder or not os.path.isdir(new_folder):
        return {"ok": False, "error": f"New folder does not exist: {new_folder}", "copied": 0, "backed_up": 0, "backup_dir": ""}
    if _is_same_or_nested(old_folder, new_folder):
        return {"ok": False, "error": "Old and new folders overlap; refusing to migrate saves.", "copied": 0, "backed_up": 0, "backup_dir": ""}

    detected = detect_folder_saves(old_folder, old_runner, new_folder, new_runner)
    if detected["total_files"] == 0:
        return {"ok": True, "copied": 0, "backed_up": 0, "backup_dir": "", "summary": ""}

    broot = Path(backup_root) if backup_root else (Path(paths.RUNTIME_DIR) / "backups" / "saves")
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    safe_gid = library.sanitize_id(gid, "game")
    backup_dir = broot / f"{safe_gid}-{stamp}"

    copied = 0
    backed_up = 0
    try:
        for loc in detected["locations"]:
            src_base = os.path.join(old_folder, loc["rel_src"]) if loc["rel_src"] else old_folder
            dst_base = os.path.join(new_folder, loc["rel_dst"]) if loc["rel_dst"] else new_folder
            for rel in loc["files"]:
                src = os.path.join(src_base, rel)
                dst = os.path.join(dst_base, rel)
                if not os.path.isfile(src) or os.path.islink(src):
                    continue
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.exists(dst):
                    btarget = backup_dir / (loc["rel_dst"] or ".") / rel
                    os.makedirs(btarget.parent, exist_ok=True)
                    shutil.copy2(dst, btarget)
                    backed_up += 1
                shutil.copy2(src, dst)
                if not os.path.isfile(dst) or os.path.getsize(dst) != os.path.getsize(src):
                    raise OSError(f"Size mismatch after copying {rel}")
                copied += 1
    except OSError as exc:
        return {
            "ok": False,
            "error": f"Save migration failed: {exc}",
            "copied": copied,
            "backed_up": backed_up,
            "backup_dir": str(backup_dir) if backed_up else "",
        }

    return {
        "ok": True,
        "copied": copied,
        "backed_up": backed_up,
        "backup_dir": str(backup_dir) if backed_up else "",
        "summary": detected["summary"],
    }


def _freedesktop_trash_move(real_old: str) -> tuple[bool, str]:
    data_home = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    trash_files = os.path.join(data_home, "Trash", "files")
    trash_info = os.path.join(data_home, "Trash", "info")
    os.makedirs(trash_files, exist_ok=True)
    os.makedirs(trash_info, exist_ok=True)

    # Refuse cross-device rename so we never fall back to copy+delete in Trash helper.
    try:
        if os.stat(real_old).st_dev != os.stat(trash_files).st_dev:
            return False, "Could not move folder to Trash (cross-device and gio unavailable)."
    except OSError as exc:
        return False, f"Could not inspect Trash filesystem: {exc}"

    base = os.path.basename(real_old.rstrip(os.sep)) or "folder"
    dest_name = base
    n = 1
    while os.path.exists(os.path.join(trash_files, dest_name)) or os.path.exists(
        os.path.join(trash_info, f"{dest_name}.trashinfo")
    ):
        dest_name = f"{base}.{n}"
        n += 1

    dst = os.path.join(trash_files, dest_name)
    info_path = os.path.join(trash_info, f"{dest_name}.trashinfo")
    now_str = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    encoded_path = urllib.parse.quote(real_old, safe="/")
    info_content = f"[Trash Info]\nPath={encoded_path}\nDeletionDate={now_str}\n"
    try:
        with open(info_path, "w", encoding="utf-8") as f:
            f.write(info_content)
        os.rename(real_old, dst)
    except OSError as exc:
        try:
            if os.path.exists(info_path):
                os.unlink(info_path)
        except OSError:
            pass
        return False, f"Could not move folder to Trash: {exc}"
    return True, ""


def trash_old_folder(
    old_folder: str,
    new_folder: str = "",
    games: dict | None = None,
    skip_gids: set[str] | None = None,
    protected_dirs: list[str] | set[str] | None = None,
    permanent: bool = False,
) -> dict:
    """Safely move *old_folder* to Trash (or permanently delete if requested)."""
    raw = str(old_folder or "").strip()
    if not raw:
        return {"ok": False, "error": "Old folder path is empty."}
    if os.path.islink(raw):
        return {"ok": False, "error": "Refusing to remove a symlinked folder."}
    if not os.path.isdir(raw):
        return {"ok": False, "error": f"Old folder does not exist: {raw}"}

    real_old = _real_path(raw)
    home = _real_path(os.path.expanduser("~"))
    protected = {_real_path(p) for p in (protected_dirs or ()) if p}
    if home:
        protected.add(home)

    if real_old in _SYSTEM_FORBIDDEN_DIRS or real_old in protected:
        return {"ok": False, "error": f"Refusing to remove protected folder: {real_old}"}
    if len(Path(real_old).parts) < 3:
        return {"ok": False, "error": f"Refusing to remove shallow folder: {real_old}"}
    if os.path.ismount(real_old):
        return {"ok": False, "error": f"Refusing to remove mount point: {real_old}"}

    if new_folder and _is_same_or_nested(real_old, new_folder):
        return {"ok": False, "error": "Old and new folders overlap; refusing to remove old folder."}

    skips = set(skip_gids or ())
    if isinstance(games, dict):
        for gid, g in games.items():
            if gid in skips or not isinstance(g, dict):
                continue
            cat = g.get("catalog") if isinstance(g.get("catalog"), dict) else {}
            if str(cat.get("archived") or "0") == "1":
                continue
            ef = _folder_for_entry(str(g.get("runner") or "proton"), str(g.get("path") or ""))
            if ef and _is_same_or_nested(ef, real_old):
                return {
                    "ok": False,
                    "error": f"Another library entry ('{g.get('name') or gid}') still uses this folder.",
                }

    method = "permanent" if permanent else "trash"
    if permanent:
        try:
            shutil.rmtree(real_old)
        except OSError as exc:
            return {"ok": False, "error": f"Could not delete folder: {exc}"}
    else:
        gio = shutil.which("gio")
        trash_put = shutil.which("trash-put")
        if gio:
            proc = subprocess.run([gio, "trash", "--", raw], capture_output=True, text=True, timeout=30)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip() or f"gio trash exited {proc.returncode}"
                return {"ok": False, "error": err}
        elif trash_put:
            proc = subprocess.run([trash_put, "--", raw], capture_output=True, text=True, timeout=30)
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip() or f"trash-put exited {proc.returncode}"
                return {"ok": False, "error": err}
        else:
            ok, err = _freedesktop_trash_move(real_old)
            if not ok:
                return {"ok": False, "error": err}

    # Best-effort cleanup of empty single-child wrapper dir (never touch protected dirs/home/mounts).
    parent = os.path.dirname(real_old)
    if (
        parent
        and parent not in _SYSTEM_FORBIDDEN_DIRS
        and parent not in protected
        and not os.path.ismount(parent)
        and len(Path(parent).parts) >= 3
        and os.path.isdir(parent)
    ):
        try:
            if not os.listdir(parent):
                os.rmdir(parent)
        except OSError:
            pass

    return {"ok": True, "removed": real_old, "method": method}


def match_existing_game(
    path: str,
    runner: str = "",
    name: str = "",
    games: dict | None = None,
    extra_sources: list[dict] | None = None,
    skip_gids: set[str] | None = None,
    *,
    library_index: dict | None = None,
    local_meta: dict | None = None,
) -> dict:
    """Find an existing library game that *path* is likely a newer/replacement version of."""
    raw_path = str(path or "").strip()
    if not raw_path:
        return {"ok": True, "matched": False}
    if library_index is None:
        if games is None:
            games = store.load_games()
        if not isinstance(games, dict):
            games = {}

    cand = _candidate_identity(
        raw_path, runner, name, extra_sources=extra_sources, local_meta=local_meta,
    )
    new_real_path = _real_path(cand["target"])
    new_folder = cand["folder"]
    new_real_folder = _real_path(new_folder)
    skips = set(skip_gids or ())

    best = None
    best_rank = None

    if library_index is not None:
        records = library_index["records"]
        candidate_gids: set[str] = set()
        by_dlsite = library_index["by_dlsite"]
        for code in cand["dlsite_codes"]:
            gids = by_dlsite.get(code)
            if gids:
                candidate_gids.update(gids)
        by_provider_id = library_index["by_provider_id"]
        for pid in cand["provider_ids"]:
            gids = by_provider_id.get(pid)
            if gids:
                candidate_gids.update(gids)
        by_title_key = library_index["by_title_key"]
        for tk in cand["title_keys"]:
            gids = by_title_key.get(tk)
            if gids:
                candidate_gids.update(gids)
        iter_gids = candidate_gids
    else:
        records = None
        iter_gids = games.keys()

    for gid in iter_gids:
        if gid in skips:
            continue
        if records is not None:
            rec = records[gid]
            g = rec["game"]
            ep = rec["ep"]
            er = rec["er"]
            ef = rec["ef"]
            ep_real = rec["ep_real"]
            ef_real = rec["ef_real"]
            eid = rec["identity"]
            archived = rec["archived"]
            old_ver = rec["version"]
            richness = rec["richness"]
        else:
            g = games[gid]
            if not isinstance(g, dict):
                continue
            ep = str(g.get("path") or "").strip()
            er = str(g.get("runner") or "proton")
            ef = _folder_for_entry(er, ep)
            ep_real = _real_path(ep)
            ef_real = _real_path(ef)
            eid = None
            cat = g.get("catalog") if isinstance(g.get("catalog"), dict) else {}
            archived = str(cat.get("archived") or "0") == "1"
            old_ver = None
            richness = None

        # Exact same path or same folder is already-in-library, not an upgrade.
        if ep_real and ep_real == new_real_path:
            continue
        if ef_real and new_real_folder and ef_real == new_real_folder:
            continue

        if eid is None:
            eid = entry_identity(gid, g)
        score = 0
        reason = ""

        if cand["dlsite_codes"] and (cand["dlsite_codes"] & eid["dlsite_codes"]):
            score = 100
            reason = "dlsite_code"
        elif cand["provider_ids"] and (cand["provider_ids"] & eid["provider_ids"]):
            score = 100
            reason = "provider_id"
        elif cand["title_keys"] and (cand["title_keys"] & eid["title_keys"]):
            score = 95 if er == cand["runner"] else 90
            reason = "title_match"

        if score == 0:
            continue

        old_exists = bool(ef) and os.path.isdir(ef) and not _is_same_or_nested(ef, new_folder)
        if old_ver is None:
            old_ver = _entry_version(g)
        if richness is None:
            richness = _entry_catalog_richness(g)
        vcmp = compare_versions(old_ver, cand["version"])
        rank = (
            score,
            richness,
            1 if (archived or not old_exists) else 0,
            1 if vcmp == 1 else 0,
            gid,
        )
        if best_rank is None or rank > best_rank:
            best_rank = rank
            best = (gid, g, er, ep, ef, archived, old_exists, old_ver, vcmp, reason)

    if best is None:
        return {
            "ok": True,
            "matched": False,
            "clean_title": cand["clean_title"],
            "new_version": cand["version"],
            "new_folder": new_folder,
            "new_target": cand["target"],
            "new_runner": cand["runner"],
        }

    gid, g, er, ep, ef, archived, old_exists, old_ver, vcmp, reason = best
    if vcmp == 1:
        relation = "upgrade"
    elif vcmp == -1:
        relation = "downgrade"
    elif vcmp == 0:
        relation = "same_version"
    elif archived or not old_exists:
        relation = "relink"
    else:
        relation = "possible_upgrade"

    saves = (
        detect_folder_saves(ef, er, new_folder, cand["runner"])
        if old_exists
        else {"total_files": 0, "total_bytes": 0, "locations": [], "summary": ""}
    )

    return {
        "ok": True,
        "matched": True,
        "gid": gid,
        "existing_name": str(g.get("name") or gid),
        "existing_runner": er,
        "existing_path": ep,
        "existing_archived": archived,
        "old_folder": ef,
        "old_folder_exists": old_exists,
        "old_version": old_ver,
        "new_folder": new_folder,
        "new_target": cand["target"],
        "new_runner": cand["runner"],
        "new_version": cand["version"],
        "clean_title": cand["clean_title"],
        "relation": relation,
        "match_reason": reason,
        "saves": saves,
    }


def _merge_catalog_missing(dst: dict, src: dict) -> dict:
    """Copy non-empty catalog fields and unique sources from *src* into *dst* without clobbering."""
    out = library.normalize_catalog(dst)
    other = library.normalize_catalog(src)
    for k in (
        "dev_status", "user_status", "installed_version", "latest_version",
        "preferred_title", "original_name", "developer", "release_date",
        "updated_date", "cover", "icon_source", "synopsis", "notes", "added_at",
    ):
        cur = out.get(k)
        cand = other.get(k)
        if (not cur or cur in ("none", "unknown")) and cand and cand not in ("none", "unknown"):
            out[k] = cand
    if not out.get("rating") and other.get("rating"):
        out["rating"] = other["rating"]
    if out.get("favorite") != "1" and other.get("favorite") == "1":
        out["favorite"] = "1"
    if other.get("tags"):
        seen = {t.lower() for t in (out.get("tags") or [])}
        merged_tags = list(out.get("tags") or [])
        for t in other["tags"]:
            if t.lower() not in seen:
                seen.add(t.lower())
                merged_tags.append(t)
        out["tags"] = merged_tags
    if other.get("sources"):
        seen_src = {(s.get("provider"), s.get("id")) for s in (out.get("sources") or []) if isinstance(s, dict)}
        merged_src = list(out.get("sources") or [])
        for s in other["sources"]:
            key = (s.get("provider"), s.get("id"))
            if key not in seen_src:
                seen_src.add(key)
                merged_src.append(s)
        out["sources"] = merged_src
    return out


def apply_upgrade(
    gid: str,
    new_path: str,
    new_runner: str = "",
    new_version: str = "",
    migrate_saves_flag: bool = True,
    remove_old_folder_flag: bool = False,
    merge_remove_gid: str = "",
    protected_dirs: list[str] | set[str] | None = None,
    permanent: bool = False,
    backup_root: str | Path | None = None,
) -> dict:
    """Atomically upgrade library entry *gid* to *new_path*, optionally migrating saves and trashing old folder."""
    games = store.load_games()
    if gid not in games or not isinstance(games[gid], dict):
        return {"ok": False, "error": f"Game not found in library: {gid}"}

    target_path = str(new_path or "").strip()
    if not target_path or not os.path.exists(target_path):
        return {"ok": False, "error": f"New path does not exist: {target_path}"}

    old_entry = games[gid]
    old_runner = str(old_entry.get("runner") or "proton")
    old_path = str(old_entry.get("path") or "")
    old_folder = _folder_for_entry(old_runner, old_path)

    eff_runner = new_runner.strip() if new_runner else old_runner
    if eff_runner not in ("proton", "rpgmaker", "native"):
        return {"ok": False, "error": f"Invalid runner: {eff_runner}"}
    if eff_runner == "rpgmaker" and not os.path.isdir(target_path):
        return {"ok": False, "error": "The RPG Maker runner needs the game folder, not a file."}
    if eff_runner == "proton" and os.path.isdir(target_path):
        return {"ok": False, "error": "The Proton runner needs a .exe file, not a folder."}

    new_folder = _folder_for_entry(eff_runner, target_path)
    old_folder_exists = (
        bool(old_folder)
        and os.path.isdir(old_folder)
        and bool(new_folder)
        and not _is_same_or_nested(old_folder, new_folder)
    )

    # Also consider merge_remove_gid's folder as old_folder if gid's own old folder is missing.
    snap_source_entry = old_entry
    if not old_folder_exists and merge_remove_gid and merge_remove_gid in games and merge_remove_gid != gid:
        mg = games[merge_remove_gid]
        if isinstance(mg, dict):
            m_folder = _folder_for_entry(str(mg.get("runner") or "proton"), str(mg.get("path") or ""))
            if m_folder and os.path.isdir(m_folder) and not _is_same_or_nested(m_folder, new_folder):
                old_folder = m_folder
                old_runner = str(mg.get("runner") or "proton")
                snap_source_entry = dict(mg)
                old_folder_exists = True

    saves_copied = 0
    saves_backup_dir = ""
    pre_update_warning = ""
    if migrate_saves_flag and old_folder_exists:
        try:
            from . import saves
            snap_res = saves.create_snapshot(gid, snap_source_entry, label="pre-update", kind="pre-update", backup_root=backup_root)
            if not snap_res.get("ok") and not snap_res.get("skipped"):
                pre_update_warning = str(snap_res.get("error") or "Pre-update snapshot failed.")
        except Exception as exc:
            pre_update_warning = f"Pre-update snapshot failed: {exc}"
        mres = migrate_saves(
            old_folder,
            new_folder,
            old_runner=old_runner,
            new_runner=eff_runner,
            gid=gid,
            backup_root=backup_root,
        )
        if not mres.get("ok"):
            return {
                "ok": False,
                "error": mres.get("error") or "Save migration failed.",
                "saves_copied": mres.get("copied", 0),
                "saves_backup_dir": mres.get("backup_dir", ""),
            }
        saves_copied = int(mres.get("copied") or 0)
        saves_backup_dir = str(mres.get("backup_dir") or "")

    eff_version = str(new_version or "").strip()
    if not eff_version:
        eff_version = str(catalog_local.detect_local_metadata(target_path, eff_runner, "").get("detected_version") or "").strip()

    merged_removed = ""
    transfer_upscale = None

    def _mutate(cur_games: dict) -> dict:
        nonlocal merged_removed, transfer_upscale
        if gid not in cur_games or not isinstance(cur_games[gid], dict):
            raise ValueError(f"Game '{gid}' disappeared from library.")
        entry = dict(cur_games[gid])
        cat = library.normalize_catalog(entry.get("catalog"))

        if merge_remove_gid and merge_remove_gid != gid and merge_remove_gid in cur_games:
            mg = cur_games.pop(merge_remove_gid)
            merged_removed = merge_remove_gid
            if isinstance(mg, dict):
                cat = _merge_catalog_missing(cat, mg.get("catalog"))
                transfer_upscale = merge_remove_gid

        entry["path"] = target_path
        entry["runner"] = eff_runner
        cat["archived"] = "0"
        if eff_version:
            cat["installed_version"] = eff_version
            ign = str(cat.get("ignored_version") or "").strip()
            lat = str(cat.get("latest_version") or "").strip()
            if ign:
                c_ign = compare_versions(ign, eff_version)
                c_lat = compare_versions(lat, eff_version) if lat else None
                if (c_ign is not None and c_ign >= 0) or (c_lat is not None and c_lat >= 0):
                    cat["ignored_version"] = ""
        entry["catalog"] = cat
        cur_games[gid] = entry
        return cur_games

    try:
        updated_games = store.mutate_games(_mutate, backup=True)
    except Exception as exc:
        return {
            "ok": False,
            "error": str(exc),
            "saves_copied": saves_copied,
            "saves_backup_dir": saves_backup_dir,
        }

    if transfer_upscale:
        def _mut_up(up_doc: dict) -> dict:
            ug = up_doc.get("games")
            if not isinstance(ug, dict):
                return up_doc
            if transfer_upscale in ug:
                old_prof = ug.pop(transfer_upscale)
                if gid not in ug and isinstance(old_prof, dict):
                    ug[gid] = old_prof
            return up_doc
        try:
            store.mutate_json(paths.UPSCALE_JSON, _mut_up, {"games": {}}, backup=False)
        except Exception:
            pass

    old_folder_removed = False
    old_folder_warning = pre_update_warning
    if remove_old_folder_flag and old_folder_exists:
        skip = {gid}
        if merged_removed:
            skip.add(merged_removed)
        tres = trash_old_folder(
            old_folder,
            new_folder=new_folder,
            games=updated_games,
            skip_gids=skip,
            protected_dirs=protected_dirs,
            permanent=permanent,
        )
        if tres.get("ok"):
            old_folder_removed = True
        else:
            trash_err = str(tres.get("error") or "Could not remove old folder.")
            old_folder_warning = " | ".join(w for w in (old_folder_warning, trash_err) if w)

    return {
        "ok": True,
        "gid": gid,
        "path": target_path,
        "runner": eff_runner,
        "installed_version": eff_version,
        "saves_copied": saves_copied,
        "saves_backup_dir": saves_backup_dir,
        "old_folder_removed": old_folder_removed,
        "old_folder_warning": old_folder_warning,
        "merged_removed_gid": merged_removed,
    }
