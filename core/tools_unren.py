"""UnRenPy — Linux-native port of UnRen for Ren'Py games in Migaki.

Provides pure-Python RPA archive extraction (RPA-1.0 / 2.0 / 3.0 / 3.2),
``.rpyc`` / ``.rpymc`` decompilation via the bundled MIT-licensed ``unrpyc``
decompiler (Python 3), and reversible Ren'Py tweak scripts matching UnRen's
classic options:

  1. Extract RPA packages (``game/*.rpa`` and subfolders)
  2. Decompile ``.rpyc`` / ``.rpymc`` files
  3. Enable Console (Shift+O) & Developer Menu (Shift+D) -> ``unren-dev.rpy``
  4. Enable Quick Save (F5) & Quick Load (F9) -> ``unren-quick.rpy``
  5. Force Enable Skipping of Unseen Content (Ctrl / Tab) -> ``unren-skip.rpy``
  6. Force Enable Rollback (Scroll Wheel / PgUp) -> ``unren-rollback.rpy``

Everything is pure Python 3, non-destructive (existing files are preserved
unless ``overwrite=True``), skips Migaki's own managed files, and tracks
installed tweaks in ``tools_state.json`` for clean removal.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import pickle
import subprocess
import sys
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import paths, store as _store
from .library import slugify
from .tools_renpy import (
    LEGACY_TEXTBOX_PLUGIN_NAME,
    TEXTBOX_PLUGIN_NAME,
    URM_FILENAME,
    _SafeDataUnpickler,
    _backup_file,
    find_game_dir,
)

# ---------------------------------------------------------------------------
# UnRen tweak definitions (Options 3-6)
# ---------------------------------------------------------------------------

TWEAK_DEV = "unren_dev"
TWEAK_QUICK = "unren_quick"
TWEAK_SKIP = "unren_skip"
TWEAK_ROLLBACK = "unren_rollback"

UNRPYC_SCRIPT = Path(__file__).resolve().parent / "unrpyc" / "unrpyc.py"


@dataclass(frozen=True)
class TweakSpec:
    key: str
    filename: str
    label: str
    description: str
    source: str

    @property
    def stem(self) -> str:
        return Path(self.filename).stem


TWEAKS: dict[str, TweakSpec] = {
    TWEAK_DEV: TweakSpec(
        key=TWEAK_DEV,
        filename="unren-dev.rpy",
        label="Console & Developer Menu (Shift+O / Shift+D)",
        description="Enables Ren'Py console (Shift+O) and developer menu (Shift+D).",
        source=(
            "# Managed by Migaki UnRenPy — Console & Developer Menu\n"
            "init 999 python:\n"
            "    config.developer = True\n"
            "    config.console = True\n"
        ),
    ),
    TWEAK_QUICK: TweakSpec(
        key=TWEAK_QUICK,
        filename="unren-quick.rpy",
        label="Quick Save & Quick Load (F5 / F9)",
        description="Binds F5 to Quick Save and F9 to Quick Load.",
        source=(
            "# Managed by Migaki UnRenPy — Quick Save & Quick Load\n"
            "init 999 python:\n"
            "    try:\n"
            "        config.underlay[0].keymap['quickSave'] = QuickSave()\n"
            "        config.keymap['quickSave'] = ['K_F5']\n"
            "        config.underlay[0].keymap['quickLoad'] = QuickLoad()\n"
            "        config.keymap['quickLoad'] = ['K_F9']\n"
            "    except Exception:\n"
            "        pass\n"
        ),
    ),
    TWEAK_SKIP: TweakSpec(
        key=TWEAK_SKIP,
        filename="unren-skip.rpy",
        label="Force Skip Unseen Content (Ctrl / Tab)",
        description="Allows skipping unread dialogue and scenes using Ctrl or Tab.",
        source=(
            "# Managed by Migaki UnRenPy — Force Skip Unseen\n"
            "init 999 python:\n"
            "    _preferences.skip_unseen = True\n"
            "    renpy.game.preferences.skip_unseen = True\n"
            "    renpy.config.allow_skipping = True\n"
            "    renpy.config.fast_skipping = True\n"
        ),
    ),
    TWEAK_ROLLBACK: TweakSpec(
        key=TWEAK_ROLLBACK,
        filename="unren-rollback.rpy",
        label="Force Rollback (Scroll Wheel / PgUp)",
        description="Unblocks rollback and enables mouse wheel / Page Up rewind.",
        source=(
            "# Managed by Migaki UnRenPy — Force Rollback\n"
            "init 999 python:\n"
            "    renpy.config.rollback_enabled = True\n"
            "    renpy.config.hard_rollback_limit = 256\n"
            "    renpy.config.rollback_length = 256\n"
            "    def unren_noblock(*args, **kwargs):\n"
            "        return\n"
            "    renpy.block_rollback = unren_noblock\n"
            "    try:\n"
            "        config.keymap['rollback'] = ['K_PAGEUP', 'repeat_K_PAGEUP', 'K_AC_BACK', 'mousedown_4']\n"
            "    except Exception:\n"
            "        pass\n"
        ),
    ),
}

TWEAK_ORDER: tuple[str, ...] = (
    TWEAK_DEV,
    TWEAK_QUICK,
    TWEAK_SKIP,
    TWEAK_ROLLBACK,
)

_MANAGED_SKIP_STEMS = {
    TEXTBOX_PLUGIN_NAME,
    LEGACY_TEXTBOX_PLUGIN_NAME,
    "un",
    *(spec.stem for spec in TWEAKS.values()),
}


# ---------------------------------------------------------------------------
# Small filesystem & state helpers
# ---------------------------------------------------------------------------

def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path: str | Path, data: bytes) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=target.name + ".", suffix=".migaki.tmp", dir=str(target.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, target)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _state_path(state_path: str | Path | None) -> Path:
    return Path(state_path) if state_path else Path(paths.TOOLS_STATE_JSON)


def _load_state(state_path: str | Path | None) -> dict:
    try:
        with open(_state_path(state_path), encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
    except (OSError, ValueError):
        pass
    return {}


def _save_state(state_path: str | Path | None, data: dict) -> None:
    path = _state_path(state_path)
    _store.save_json(str(path), data, backup=True)


def _mutate_state(state_path: str | Path | None, mutator) -> dict:
    path = str(_state_path(state_path))

    def _apply(data):
        _store.require_object(data, path)
        mutator(data)

    return _store.mutate_json(path, _apply, {}, backup=True)


def _state_unren(state: dict, slug: str) -> dict:
    ns = state.get("renpy")
    if not isinstance(ns, dict):
        ns = state["renpy"] = {}
    game = ns.get(slug)
    if not isinstance(game, dict):
        game = ns[slug] = {}
    unren = game.get("unren")
    if not isinstance(unren, dict):
        unren = game["unren"] = {}
    return unren


def _game_key(game_dir: str | Path, game_id: str = "") -> str:
    if game_id:
        return slugify(str(game_id))
    return slugify(Path(game_dir).name)


def _safe_dest_path(dest_root: Path, rel_name: str, resolved_root: Path | None = None) -> Path | None:
    """Resolve an archive member path inside ``dest_root``, blocking traversal."""
    cleaned = rel_name.replace("\\", "/").lstrip("/")
    if not cleaned:
        return None
    parts = [p for p in cleaned.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    root = resolved_root if resolved_root is not None else dest_root.resolve()
    target = (root / Path(*parts)).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        return None
    return target


# ---------------------------------------------------------------------------
# RPA Archive Extraction (RPA-1.0 / 2.0 / 3.0 / 3.2)
# ---------------------------------------------------------------------------

_MAX_INDEX_BYTES = 64 * 1024 * 1024


def _decompress_stream(handle, chunk_size: int = 1024 * 1024,
                       limit: int = _MAX_INDEX_BYTES) -> bytes:
    decomp = zlib.decompressobj()
    out = bytearray()
    while not decomp.eof:
        chunk = handle.read(chunk_size)
        if not chunk:
            break
        out.extend(decomp.decompress(chunk, max(0, limit - len(out)) + 1))
        if len(out) > limit:
            raise ValueError(f"Archive index exceeds {limit} bytes.")
    tail = decomp.flush()
    if len(out) + len(tail) > limit:
        raise ValueError(f"Archive index exceeds {limit} bytes.")
    out.extend(tail)
    return bytes(out)


def _unpickle_index(raw: bytes) -> dict:
    """Data-only unpickling for RPA indexes; never executes globals."""
    if len(raw) > _MAX_INDEX_BYTES:
        raise ValueError(f"Archive index exceeds {_MAX_INDEX_BYTES} bytes.")
    try:
        data = _SafeDataUnpickler(io.BytesIO(raw), encoding="latin1").load()
    except Exception as exc:
        raise ValueError(f"Unsafe or malformed RPA index: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("Archive index is not a dictionary.")
    return data


def _read_rpa_index(rpa_path: Path) -> tuple[str, dict[str, list[tuple[int, int, bytes]]]]:
    """Parse an RPA archive header and return ``(version, normalized_index)``."""
    with open(rpa_path, "rb") as handle:
        header = handle.readline(256)
        key = 0
        if header.startswith(b"RPA-3.2 "):
            version = "3.2"
            parts = header.split()
            if len(parts) < 4:
                raise ValueError("Malformed RPA-3.2 header.")
            offset = int(parts[1], 16)
            for token in parts[3:]:
                key ^= int(token, 16)
            handle.seek(offset)
            raw_index = _unpickle_index(_decompress_stream(handle))
        elif header.startswith(b"RPA-3.0 "):
            version = "3.0"
            parts = header.split()
            if len(parts) < 3:
                raise ValueError("Malformed RPA-3.0 header.")
            offset = int(parts[1], 16)
            for token in parts[2:]:
                key ^= int(token, 16)
            handle.seek(offset)
            raw_index = _unpickle_index(_decompress_stream(handle))
        elif header.startswith(b"RPA-2.0 "):
            version = "2.0"
            parts = header.split()
            if len(parts) < 2:
                raise ValueError("Malformed RPA-2.0 header.")
            offset = int(parts[1], 16)
            handle.seek(offset)
            raw_index = _unpickle_index(_decompress_stream(handle))
        else:
            rpi_path = rpa_path.with_suffix(".rpi")
            if not rpi_path.is_file():
                raise ValueError("Unsupported or unrecognized RPA header.")
            version = "1.0"
            with open(rpi_path, "rb") as rpi_handle:
                raw_index = _unpickle_index(_decompress_stream(rpi_handle))

    normalized: dict[str, list[tuple[int, int, bytes]]] = {}
    for raw_name, entries in raw_index.items():
        if isinstance(raw_name, bytes):
            name = raw_name.decode("utf-8", "replace")
        else:
            name = str(raw_name)
        spans: list[tuple[int, int, bytes]] = []
        for entry in entries:
            if len(entry) == 2:
                off, length = entry
                prefix: bytes = b""
            else:
                off, length, raw_prefix = entry[0], entry[1], entry[2]
                if isinstance(raw_prefix, bytes):
                    prefix = raw_prefix
                elif isinstance(raw_prefix, str):
                    prefix = raw_prefix.encode("latin1")
                else:
                    prefix = b""
            try:
                clean_off = int(off) ^ key
                clean_len = int(length) ^ key
            except (TypeError, ValueError) as exc:
                raise ValueError(f"Invalid span for archive member '{name}'.") from exc
            if clean_off < 0 or clean_len < 0 or len(prefix) > clean_len:
                raise ValueError(f"Invalid span bounds for archive member '{name}'.")
            spans.append((clean_off, clean_len, prefix))
        normalized[name] = spans
    return version, normalized


def list_rpa_archives(game_dir: Path) -> list[Path]:
    """Return game ``.rpa`` files under ``game/``, excluding Migaki's URM archive."""
    archives: list[Path] = []
    for path in sorted(game_dir.rglob("*.rpa")):
        if not path.is_file():
            continue
        if path.name.lower() == URM_FILENAME.lower():
            continue
        archives.append(path)
    return archives


def extract_rpa_archive(
    rpa_path: str | Path,
    dest_dir: str | Path,
    overwrite: bool = False,
) -> dict:
    """Extract a single ``.rpa`` archive into ``dest_dir`` safely."""
    src = Path(rpa_path)
    dest = Path(dest_dir)
    extracted = 0
    skipped = 0
    errors: list[str] = []

    try:
        version, index = _read_rpa_index(src)
    except Exception as exc:
        return {
            "ok": False,
            "archive": src.name,
            "version": "",
            "extracted": 0,
            "skipped": 0,
            "errors": [f"{src.name}: {exc}"],
        }

    resolved_dest_str = os.path.realpath(str(dest))
    resolved_dest = Path(resolved_dest_str)
    dir_real_cache: dict[str, str] = {"": resolved_dest_str}
    created_dirs: set[str] = {resolved_dest_str}

    def _safe_member_target(raw_member: str) -> Path | None:
        normalized = raw_member.replace("\\", "/")
        parts = [p for p in normalized.split("/") if p not in ("", ".")]
        if not parts or normalized.startswith("/") or any(p == ".." for p in parts):
            return None
        if len(parts[0]) >= 2 and parts[0][1] == ":":
            return None
        parent_key = "/".join(parts[:-1])
        real_parent = dir_real_cache.get(parent_key)
        if real_parent is None:
            cand_parent = os.path.realpath(os.path.join(resolved_dest_str, parent_key))
            if cand_parent != resolved_dest_str and not cand_parent.startswith(resolved_dest_str + os.sep):
                return None
            real_parent = cand_parent
            dir_real_cache[parent_key] = real_parent
        cand = os.path.join(real_parent, parts[-1])
        if os.path.islink(cand):
            resolved = os.path.realpath(cand)
            if resolved != resolved_dest_str and not resolved.startswith(resolved_dest_str + os.sep):
                return None
            return Path(resolved)
        return Path(cand)

    def _first_span_offset(item) -> int:
        spans = item[1]
        if spans:
            return spans[0][0]
        return 0

    with open(src, "rb") as handle:
        handle.seek(0, os.SEEK_END)
        archive_size = handle.tell()
        for member, spans in sorted(index.items(), key=_first_span_offset):
            target = _safe_member_target(member)
            if target is None:
                errors.append(f"{src.name}: skipped unsafe path '{member}'")
                continue
            if target.exists() and not overwrite:
                skipped += 1
                continue
            bad_span = False
            for off, length, prefix in spans:
                remaining_len = max(0, length - len(prefix))
                if off < 0 or off + remaining_len > archive_size:
                    errors.append(f"{src.name}/{member}: span escapes archive bounds")
                    bad_span = True
                    break
            if bad_span:
                continue
            try:
                parent_str = os.path.dirname(str(target))
                if parent_str not in created_dirs:
                    os.makedirs(parent_str, exist_ok=True)
                    created_dirs.add(parent_str)
                with open(target, "wb") as out:
                    for off, length, prefix in spans:
                        if prefix:
                            out.write(prefix)
                        remaining = max(0, length - len(prefix))
                        if remaining > 0:
                            handle.seek(off)
                            while remaining > 0:
                                chunk = handle.read(min(remaining, 1024 * 1024))
                                if not chunk:
                                    break
                                out.write(chunk)
                                remaining -= len(chunk)
                extracted += 1
            except OSError as exc:
                errors.append(f"{src.name}/{member}: {exc}")

    return {
        "ok": len(errors) == 0,
        "archive": src.name,
        "version": version,
        "extracted": extracted,
        "skipped": skipped,
        "errors": errors,
    }


def extract_all_rpas(
    game_path: str | Path,
    overwrite: bool = False,
) -> dict:
    """Extract all ``.rpa`` archives found inside a Ren'Py ``game/`` directory."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return {
            "ok": False,
            "message": "Ren'Py game/ directory not found.",
            "archives": 0,
            "extracted": 0,
            "skipped": 0,
            "failed_archives": 0,
            "logs": [],
        }

    archives = list_rpa_archives(renpy_game)
    if not archives:
        return {
            "ok": True,
            "message": "No .rpa archives found in game/.",
            "archives": 0,
            "extracted": 0,
            "skipped": 0,
            "failed_archives": 0,
            "logs": ["No .rpa files found under " + str(renpy_game)],
        }

    total_extracted = 0
    total_skipped = 0
    failed_archives = 0
    logs: list[str] = []

    for rpa in archives:
        dest = rpa.parent
        res = extract_rpa_archive(rpa, dest, overwrite=overwrite)
        if res["ok"]:
            total_extracted += res["extracted"]
            total_skipped += res["skipped"]
            logs.append(
                f"RPA-{res['version']} {rpa.name}: "
                f"{res['extracted']} extracted, {res['skipped']} skipped"
            )
        else:
            failed_archives += 1
            total_extracted += res["extracted"]
            total_skipped += res["skipped"]
            for err in res["errors"][:5]:
                logs.append(f"ERROR: {err}")

    ok = failed_archives == 0 or total_extracted > 0
    msg = (
        f"Unpacked {len(archives) - failed_archives}/{len(archives)} RPA archive(s): "
        f"{total_extracted} file(s) extracted"
    )
    if total_skipped:
        msg += f", {total_skipped} already existed"
    if failed_archives:
        msg += f", {failed_archives} archive error(s)"
    return {
        "ok": ok,
        "message": msg,
        "archives": len(archives),
        "extracted": total_extracted,
        "skipped": total_skipped,
        "failed_archives": failed_archives,
        "logs": logs,
    }


# ---------------------------------------------------------------------------
# .rpyc / .rpymc Decompilation via bundled core/unrpyc
# ---------------------------------------------------------------------------

_SKIP_ASSET_DIRS = frozenset({"cache", "saves"})


def list_rpyc_files(game_dir: Path) -> list[Path]:
    """Return decompilable ``.rpyc`` / ``.rpymc`` files under ``game/``."""
    found: list[Path] = []
    stack = [str(game_dir)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() not in _SKIP_ASSET_DIRS:
                                stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            name_l = entry.name.lower()
                            if name_l.endswith((".rpyc", ".rpymc")):
                                stem = os.path.splitext(entry.name)[0]
                                if stem not in _MANAGED_SKIP_STEMS:
                                    found.append(Path(entry.path))
                    except OSError:
                        continue
        except OSError:
            continue
    found.sort()
    return found


def _target_rpy_for(rpyc_path: Path) -> Path:
    if rpyc_path.suffix.lower() == ".rpymc":
        return rpyc_path.with_suffix(".rpym")
    return rpyc_path.with_suffix(".rpy")


def decompile_rpyc_files(
    game_path: str | Path,
    overwrite: bool = False,
    try_harder: bool = False,
) -> dict:
    """Decompile ``.rpyc`` / ``.rpymc`` files in ``game/`` using bundled unrpyc."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return {
            "ok": False,
            "message": "Ren'Py game/ directory not found.",
            "total": 0,
            "decompiled": 0,
            "skipped": 0,
            "failed": 0,
            "logs": [],
        }

    if not UNRPYC_SCRIPT.is_file():
        return {
            "ok": False,
            "message": f"Bundled unrpyc script missing: {UNRPYC_SCRIPT}",
            "total": 0,
            "decompiled": 0,
            "skipped": 0,
            "failed": 0,
            "logs": [],
        }

    rpyc_files = list_rpyc_files(renpy_game)
    if not rpyc_files:
        return {
            "ok": True,
            "message": "No .rpyc files found in game/.",
            "total": 0,
            "decompiled": 0,
            "skipped": 0,
            "failed": 0,
            "logs": ["No .rpyc/.rpymc files found under " + str(renpy_game)],
        }

    to_process: list[Path] = []
    skipped = 0
    for src in rpyc_files:
        dst = _target_rpy_for(src)
        if dst.is_file() and not overwrite:
            skipped += 1
        else:
            to_process.append(src)

    if not to_process:
        return {
            "ok": True,
            "message": f"All {skipped} script(s) already decompiled.",
            "total": len(rpyc_files),
            "decompiled": 0,
            "skipped": skipped,
            "failed": 0,
            "logs": [f"Skipped {skipped} file(s) with existing .rpy output."],
        }

    # Record pre-existing mtimes when overwriting so we can verify updates.
    before_mtime: dict[Path, float | None] = {}
    for src in to_process:
        dst = _target_rpy_for(src)
        before_mtime[src] = dst.stat().st_mtime if dst.is_file() else None

    procs = max(1, min((os.cpu_count() or 2) - 1, 8, len(to_process)))
    cmd = [sys.executable, "-O", str(UNRPYC_SCRIPT), "--init-offset", "-p", str(procs)]
    if overwrite:
        cmd.append("-c")
    if try_harder:
        cmd.append("--try-harder")
    cmd.extend(str(p) for p in to_process)

    env = dict(os.environ)
    unrpyc_root = str(UNRPYC_SCRIPT.parent)
    prev_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{unrpyc_root}:{prev_py}" if prev_py else unrpyc_root

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(renpy_game),
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "ok": False,
            "message": "unrpyc timed out after 300 seconds.",
            "total": len(rpyc_files),
            "decompiled": 0,
            "skipped": skipped,
            "failed": len(to_process),
            "logs": [f"unrpyc timed out after 300s: {exc}"],
        }
    except OSError as exc:
        return {
            "ok": False,
            "message": f"Could not run unrpyc: {exc}",
            "total": len(rpyc_files),
            "decompiled": 0,
            "skipped": skipped,
            "failed": len(to_process),
            "logs": [f"unrpyc failed to start: {exc}"],
        }

    decompiled = 0
    failed = 0
    logs: list[str] = []
    for src in to_process:
        dst = _target_rpy_for(src)
        if dst.is_file() and (before_mtime[src] is None or dst.stat().st_mtime >= before_mtime[src]):
            decompiled += 1
        else:
            failed += 1
            try:
                rel = src.relative_to(renpy_game).as_posix()
            except ValueError:
                rel = src.name
            logs.append(f"Failed to decompile {rel}")

    for stream in (proc.stdout, proc.stderr):
        for line in (stream or "").splitlines():
            clean = line.strip()
            if clean and len(logs) < 80:
                logs.append(clean)

    msg = f"Decompiled {decompiled} script(s)"
    if skipped:
        msg += f", {skipped} already existed"
    if failed:
        msg += f", {failed} failed"

    return {
        "ok": failed == 0 or decompiled > 0,
        "message": msg,
        "total": len(rpyc_files),
        "decompiled": decompiled,
        "skipped": skipped,
        "failed": failed,
        "logs": logs,
    }


# ---------------------------------------------------------------------------
# Reversible UnRen Tweaks (Options 3-6)
# ---------------------------------------------------------------------------

def is_tweak_active(game_dir: Path, tweak_key: str) -> bool:
    spec = TWEAKS.get(tweak_key)
    if spec is None:
        return False
    return (game_dir / spec.filename).is_file()


def toggle_tweak(
    game_path: str | Path,
    tweak_key: str,
    enabled: bool,
    game_id: str = "",
    state_path: str | Path | None = None,
    backup_dir: str | Path | None = None,
) -> dict:
    """Install or remove one reversible UnRen ``.rpy`` tweak in ``game/``."""
    spec = TWEAKS.get(tweak_key)
    if spec is None:
        return {"ok": False, "active": False, "message": f"Unknown UnRen tweak '{tweak_key}'."}

    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return {
            "ok": False,
            "active": False,
            "message": "This folder does not look like a Ren'Py game (game/ not found).",
        }

    target = renpy_game / spec.filename
    _store.ensure_object_state(str(_state_path(state_path)))
    state = _load_state(state_path)
    slug = _game_key(renpy_game.parent, game_id)
    unren_state = _state_unren(state, slug)
    tweaks_state = unren_state.setdefault("tweaks", {})

    if enabled:
        payload = spec.source.encode("utf-8")
        # Preserve a pre-existing user/mod file before replacing it.
        if target.is_file():
            backups = Path(backup_dir) if backup_dir else Path(paths.BACKUPS_DIR)
            try:
                _backup_file(target, backups, slug, spec.filename)
            except OSError as exc:
                return {
                    "ok": False,
                    "active": is_tweak_active(renpy_game, tweak_key),
                    "message": f"Could not back up {spec.filename}: {exc}",
                }
        _atomic_write(target, payload)
        # Clear stale compiled bytecode so Ren'Py recompiles the fresh script.
        for ext in (".rpyc", ".rpyb"):
            compiled = renpy_game / f"{spec.stem}{ext}"
            if compiled.is_file():
                try:
                    compiled.unlink()
                except OSError:
                    pass
        record = {
            "filename": spec.filename,
            "sha256": _sha256_bytes(payload),
        }

        def _apply_on(st: dict) -> None:
            gs = _state_unren(st, slug)
            gs.setdefault("tweaks", {})[tweak_key] = record

        _mutate_state(state_path, _apply_on)
        return {
            "ok": True,
            "active": True,
            "message": f"Enabled {spec.label}.",
        }

    recorded = tweaks_state.get(tweak_key) or {}
    recorded_sha = recorded.get("sha256") if isinstance(recorded, dict) else ""
    managed_sha = _sha256_bytes(spec.source.encode("utf-8"))
    allowed = {h for h in (recorded_sha, managed_sha) if h}
    if target.is_file():
        try:
            actual_sha = _sha256_bytes(target.read_bytes())
        except OSError as exc:
            return {
                "ok": False,
                "active": True,
                "message": f"Could not read {spec.filename}: {exc}",
            }
        if actual_sha not in allowed:
            return {
                "ok": False,
                "active": True,
                "message": (
                    f"Kept modified {spec.filename}: its contents no longer match "
                    "the file Migaki installed."
                ),
            }
    # Remove stale compiled artifacts for the managed tweak even if the .rpy
    # is already gone (e.g. after a partial cleanup); a modified .rpy returns
    # above and keeps its bytecode untouched.
    for ext in (".rpyc", ".rpyb"):
        candidate = renpy_game / f"{spec.stem}{ext}"
        if candidate.is_file():
            try:
                candidate.unlink()
            except OSError:
                pass
    try:
        if target.is_file():
            target.unlink()
    except OSError as exc:
        return {
            "ok": False,
            "active": True,
            "message": f"Could not remove {spec.filename}: {exc}",
        }
    def _apply_off(st: dict) -> None:
        gs = _state_unren(st, slug)
        tweaks = gs.get("tweaks")
        if isinstance(tweaks, dict):
            tweaks.pop(tweak_key, None)

    _mutate_state(state_path, _apply_off)
    return {
        "ok": True,
        "active": False,
        "message": f"Disabled {spec.label}.",
    }


def toggle_all_tweaks(
    game_path: str | Path,
    enabled: bool,
    game_id: str = "",
    state_path: str | Path | None = None,
) -> dict:
    """Enable or disable all 4 UnRen tweaks (Options 3-6)."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return {
            "ok": False,
            "message": "Ren'Py game/ directory not found.",
            "logs": [],
        }

    logs: list[str] = []
    all_ok = True
    for key in TWEAK_ORDER:
        res = toggle_tweak(renpy_game, key, enabled, game_id=game_id, state_path=state_path)
        logs.append(res.get("message", ""))
        if not res.get("ok"):
            all_ok = False
    return {
        "ok": all_ok,
        "message": "Enabled all 4 UnRen tweaks." if enabled else "Disabled all UnRen tweaks.",
        "logs": logs,
    }


# ---------------------------------------------------------------------------
# High-level status & action dispatcher
# ---------------------------------------------------------------------------

def status(
    game_path: str | Path,
    game_id: str = "",
    state_path: str | Path | None = None,
) -> dict:
    """Return JSON-serializable UnRenPy status for a Ren'Py game."""
    renpy_game = find_game_dir(game_path)
    if renpy_game is None:
        return {
            "supported": False,
            "game_dir": "",
            "rpa_count": 0,
            "rpyc_count": 0,
            "rpy_count": 0,
            "active_tweak_count": 0,
            "tweaks": {
                key: {
                    "active": False,
                    "filename": spec.filename,
                    "label": spec.label,
                    "description": spec.description,
                }
                for key, spec in TWEAKS.items()
            },
        }

    # Single os.scandir pass counting integers directly without Path/sort churn.
    rpa_count = 0
    rpyc_count = 0
    rpy_count = 0
    urm_lower = URM_FILENAME.lower()
    stack = [str(renpy_game)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.lower() not in _SKIP_ASSET_DIRS:
                                stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            name_l = entry.name.lower()
                            if name_l.endswith(".rpa"):
                                if name_l != urm_lower:
                                    rpa_count += 1
                            elif name_l.endswith((".rpyc", ".rpymc")):
                                stem = os.path.splitext(entry.name)[0]
                                if stem not in _MANAGED_SKIP_STEMS:
                                    rpyc_count += 1
                            elif name_l.endswith(".rpy"):
                                stem = os.path.splitext(entry.name)[0]
                                if stem not in _MANAGED_SKIP_STEMS:
                                    rpy_count += 1
                    except OSError:
                        continue
        except OSError:
            continue

    tweaks_map: dict[str, dict] = {}
    active_count = 0
    for key in TWEAK_ORDER:
        spec = TWEAKS[key]
        active = is_tweak_active(renpy_game, key)
        if active:
            active_count += 1
        tweaks_map[key] = {
            "active": active,
            "filename": spec.filename,
            "label": spec.label,
            "description": spec.description,
        }

    return {
        "supported": True,
        "game_dir": str(renpy_game),
        "rpa_count": rpa_count,
        "rpyc_count": rpyc_count,
        "rpy_count": rpy_count,
        "active_tweak_count": active_count,
        "tweaks": tweaks_map,
    }


def run_action(
    game_path: str | Path,
    action: str,
    overwrite: bool = False,
    try_harder: bool = False,
    game_id: str = "",
    state_path: str | Path | None = None,
) -> dict:
    """Execute a high-level UnRenPy action (extract / decompile / tweaks / full)."""
    if action == "extract":
        return extract_all_rpas(game_path, overwrite=overwrite)
    if action == "decompile":
        return decompile_rpyc_files(game_path, overwrite=overwrite, try_harder=try_harder)
    if action == "extract_decompile":
        r1 = extract_all_rpas(game_path, overwrite=overwrite)
        r2 = decompile_rpyc_files(game_path, overwrite=overwrite, try_harder=try_harder)
        return {
            "ok": bool(r1.get("ok") and r2.get("ok")),
            "message": f"{r1.get('message', '')} · {r2.get('message', '')}",
            "extract": r1,
            "decompile": r2,
            "logs": list(r1.get("logs") or []) + list(r2.get("logs") or []),
        }
    if action == "tweaks_on":
        return toggle_all_tweaks(game_path, True, game_id=game_id, state_path=state_path)
    if action == "tweaks_off":
        return toggle_all_tweaks(game_path, False, game_id=game_id, state_path=state_path)
    if action == "full":
        r1 = extract_all_rpas(game_path, overwrite=overwrite)
        r2 = decompile_rpyc_files(game_path, overwrite=overwrite, try_harder=try_harder)
        r3 = toggle_all_tweaks(game_path, True, game_id=game_id, state_path=state_path)
        return {
            "ok": bool(r1.get("ok") and r2.get("ok") and r3.get("ok")),
            "message": f"{r1.get('message', '')} · {r2.get('message', '')} · {r3.get('message', '')}",
            "extract": r1,
            "decompile": r2,
            "tweaks": r3,
            "logs": list(r1.get("logs") or []) + list(r2.get("logs") or []) + list(r3.get("logs") or []),
        }
    return {"ok": False, "message": f"Unknown UnRenPy action '{action}'.", "logs": []}
