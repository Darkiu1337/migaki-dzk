"""RPG Maker MV/MZ asset decrypter for Migaki.

Pure-Python Linux-native decrypter supporting RPG Maker MV (``.rpgmvp``,
``.rpgmvo``, ``.rpgmvm``) and RPG Maker MZ (``.png_``, ``.ogg_``, ``.m4a_``)
encrypted images and audio.

Features:
- Automatic encryption key discovery from ``System.json``, ``rpg_core.js`` /
  ``rmmz_core.js``, or mathematical XOR recovery from any encrypted PNG's
  16-byte PNG+IHDR signature.
- Headerless PNG fallback restoration even when no key is available.
- Per-folder discovery and selective decryption into a subfolder inside the
  game directory (default ``migaki_decrypted/``), preserving the exact
  relative folder hierarchy without modifying any original game files.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

from .tools_rpgmaker import engine_variant, find_js_dir

FAKE_HEADER = bytes.fromhex("5250474d560000000003010000000000")
PNG_HEADER = bytes.fromhex("89504e470d0a1a0a0000000d49484452")
HEADER_LEN = 16
DEFAULT_OUTPUT_SUBDIR = "migaki_decrypted"

IMAGE_EXT_MAP: dict[str, str] = {
    ".rpgmvp": ".png",
    ".png_": ".png",
}

AUDIO_EXT_MAP: dict[str, str] = {
    ".rpgmvo": ".ogg",
    ".ogg_": ".ogg",
    ".rpgmvm": ".m4a",
    ".m4a_": ".m4a",
}

ALL_EXT_MAP: dict[str, str] = {**IMAGE_EXT_MAP, **AUDIO_EXT_MAP}

_HEX_KEY_RE = re.compile(r"^[0-9a-fA-F]{32}$")
_CORE_KEY_RE = re.compile(r"""this\._encryptionKey\s*=\s*["']([0-9a-fA-F]{32})["']""")


# ---------------------------------------------------------------------------
# Path & key helpers
# ---------------------------------------------------------------------------

def sanitize_output_subdir(name: str | None) -> str:
    """Keep the output folder name a safe single relative folder inside game root."""
    cleaned = (name or "").strip().replace("\\", "/")
    parts = [p for p in cleaned.split("/") if p not in ("", ".", "..")]
    safe = "_".join(parts)
    safe = re.sub(r"[^0-9A-Za-z._ -]+", "_", safe).strip(" .")
    return safe or DEFAULT_OUTPUT_SUBDIR


def resolve_roots(game_path: str | Path) -> tuple[Path | None, Path | None, str]:
    """Return ``(game_root, asset_root, variant)`` for an RPG Maker MV/MZ game."""
    js_dir = find_js_dir(game_path)
    if js_dir is None:
        return None, None, ""
    variant = engine_variant(js_dir)
    asset_root = js_dir.parent  # www/ on MV, Files/ on nested portable, game root on MZ
    game_root: Path | None = None
    try:
        from . import detect as _detect
        det_root = _detect.detect_engine(game_path)[3]
        if det_root and os.path.isdir(det_root):
            det_path = Path(det_root)
            if asset_root.resolve() != det_path.resolve():
                game_root = det_path
    except Exception:
        game_root = None
    if game_root is None:
        game_root = asset_root.parent if asset_root.name.lower() == "www" else asset_root
    return game_root, asset_root, variant


def recover_key_from_png_bytes(data: bytes, ignore_fake_header: bool = False) -> str | None:
    """Derive the 16-byte hex encryption key from an encrypted PNG file."""
    if len(data) < HEADER_LEN * 2:
        return None
    if not ignore_fake_header and data[:HEADER_LEN] != FAKE_HEADER:
        return None
    enc_header = data[HEADER_LEN : HEADER_LEN * 2]
    key_bytes = bytes(a ^ b for a, b in zip(enc_header, PNG_HEADER))
    return key_bytes.hex()


def detect_encryption_key(
    asset_root: Path,
    sample_png: Path | None = None,
) -> tuple[str, str]:
    """Return ``(hex_key, source)`` from System.json, core JS, or PNG header."""
    # 1. data/System.json
    system_json = asset_root / "data" / "System.json"
    if system_json.is_file():
        try:
            raw = system_json.read_text(encoding="utf-8-sig", errors="ignore")
            data = json.loads(raw)
            key = str(data.get("encryptionKey") or "").strip()
            if _HEX_KEY_RE.match(key):
                return key.lower(), "system_json"
        except (OSError, ValueError):
            pass

    # 2. js/rpg_core.js or js/rmmz_core.js
    for core_name in ("rpg_core.js", "rmmz_core.js"):
        core_js = asset_root / "js" / core_name
        if core_js.is_file():
            try:
                text = core_js.read_text(encoding="utf-8", errors="ignore")
                match = _CORE_KEY_RE.search(text)
                if match:
                    return match.group(1).lower(), "core_js"
            except OSError:
                pass

    # 3. Recover mathematically from any encrypted PNG
    if sample_png is not None and sample_png.is_file():
        try:
            with open(sample_png, "rb") as handle:
                head = handle.read(HEADER_LEN * 2)
            recovered = recover_key_from_png_bytes(head, ignore_fake_header=False)
            if not recovered:
                recovered = recover_key_from_png_bytes(head, ignore_fake_header=True)
            if recovered:
                return recovered.lower(), "png_recovered"
        except OSError:
            pass

    return "", ""


# ---------------------------------------------------------------------------
# Core binary decryption
# ---------------------------------------------------------------------------

def decrypt_bytes(
    data: bytes,
    ext: str,
    hex_key: str = "",
    ignore_fake_header: bool = False,
) -> bytes:
    """Decrypt raw RPG Maker MV/MZ asset bytes into standard PNG/OGG/M4A bytes."""
    if len(data) < HEADER_LEN * 2:
        raise ValueError("File is too small to be an encrypted RPG Maker asset.")

    if not ignore_fake_header and data[:HEADER_LEN] != FAKE_HEADER:
        raise ValueError(
            "Fake RPGMV header mismatch (enable 'Ignore fake header' if this game uses a custom header)."
        )

    ext_low = ext.lower()
    body = data[HEADER_LEN:]

    if hex_key and _HEX_KEY_RE.match(hex_key.strip()):
        key_bytes = bytes.fromhex(hex_key.strip())
        dec_head = bytes(a ^ b for a, b in zip(body[:HEADER_LEN], key_bytes))
        return dec_head + body[HEADER_LEN:]

    # Keyless fallback for PNG images (identical to Petschko's restorePngHeader)
    if ext_low in IMAGE_EXT_MAP:
        return PNG_HEADER + body[HEADER_LEN:]

    raise ValueError("Encryption key is required to decrypt audio files.")


def decrypt_file(
    src: Path,
    dest: Path,
    *,
    ext: str,
    hex_key: str = "",
    ignore_fake_header: bool = False,
) -> None:
    """Stream-decrypt an RPG Maker MV/MZ asset file directly to *dest* atomically."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    ext_low = ext.lower()
    with open(src, "rb") as fin:
        head = fin.read(HEADER_LEN * 2)
        if len(head) < HEADER_LEN * 2:
            raise ValueError("File is too small to be an encrypted RPG Maker asset.")
        if not ignore_fake_header and head[:HEADER_LEN] != FAKE_HEADER:
            raise ValueError(
                "Fake RPGMV header mismatch (enable 'Ignore fake header' if this game uses a custom header)."
            )
        enc_block = head[HEADER_LEN:]
        if hex_key and _HEX_KEY_RE.match(hex_key.strip()):
            key_bytes = bytes.fromhex(hex_key.strip())
            dec_head = bytes(a ^ b for a, b in zip(enc_block, key_bytes))
        elif ext_low in IMAGE_EXT_MAP:
            dec_head = PNG_HEADER
        else:
            raise ValueError("Encryption key is required to decrypt audio files.")

        tmp = dest.with_name(f".{dest.name}.migaki.tmp")
        try:
            with open(tmp, "wb") as fout:
                fout.write(dec_head)
                while True:
                    chunk = fin.read(1024 * 1024)
                    if not chunk:
                        break
                    fout.write(chunk)
            os.replace(tmp, dest)
        except BaseException:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise


def encrypt_bytes(data: bytes, hex_key: str) -> bytes:
    """Encrypt standard PNG/OGG/M4A bytes into RPG Maker MV/MZ format (useful for tests)."""
    if not _HEX_KEY_RE.match(hex_key.strip()):
        raise ValueError("Encryption key must be 32 hexadecimal characters.")
    if len(data) < HEADER_LEN:
        raise ValueError("Input data must be at least 16 bytes.")
    key_bytes = bytes.fromhex(hex_key.strip())
    enc_head = bytes(a ^ b for a, b in zip(data[:HEADER_LEN], key_bytes))
    return FAKE_HEADER + enc_head + data[HEADER_LEN:]


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".migaki.tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Folder scanning & batch decryption
# ---------------------------------------------------------------------------

def _iter_encrypted_files(asset_root: Path, skip_dir: Path | None = None):
    """Yield ``(file_path, rel_folder, is_image)`` for every encrypted file."""
    resolved_skip = os.path.realpath(str(skip_dir)) if skip_dir is not None else None
    skip_name = skip_dir.name if skip_dir is not None else None
    root_str = str(asset_root)

    def _walk(dir_str: str, rel_folder: str):
        try:
            with os.scandir(dir_str) as it:
                entries = list(it)
        except OSError:
            return
        dirs: list[tuple[str, str]] = []
        files: list[tuple[str, str, bool]] = []
        for entry in entries:
            name = entry.name
            if name.startswith("."):
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            if is_dir:
                if resolved_skip is not None and name == skip_name:
                    if os.path.realpath(entry.path) == resolved_skip:
                        continue
                sub_rel = name if rel_folder == "." else f"{rel_folder}/{name}"
                dirs.append((name, entry.path, sub_rel))
            else:
                dot = name.rfind(".")
                if dot == -1:
                    continue
                ext = name[dot:].lower()
                if ext in ALL_EXT_MAP:
                    files.append((name, entry.path, ext in IMAGE_EXT_MAP))
        files.sort(key=lambda item: item[0])
        for _, fpath, is_img in files:
            yield Path(fpath), rel_folder, is_img
        dirs.sort(key=lambda item: item[0])
        for _, sub_path, sub_rel in dirs:
            yield from _walk(sub_path, sub_rel)

    yield from _walk(root_str, ".")


def scan_game(
    game_path: str | Path,
    output_subdir: str = DEFAULT_OUTPUT_SUBDIR,
) -> dict:
    """Inspect an RPG Maker MV/MZ game for encrypted folders and key metadata."""
    game_root, asset_root, variant = resolve_roots(game_path)
    if game_root is None or asset_root is None:
        return {
            "supported": False,
            "engine_variant": "",
            "game_root": "",
            "asset_root": "",
            "output_subdir": DEFAULT_OUTPUT_SUBDIR,
            "output_dir": "",
            "output_exists": False,
            "encryption_key": "",
            "key_source": "",
            "image_count": 0,
            "audio_count": 0,
            "total_count": 0,
            "folders": [],
        }

    safe_sub = sanitize_output_subdir(output_subdir)
    out_dir = game_root / safe_sub
    resolved_skip = os.path.realpath(str(out_dir))
    skip_name = out_dir.name

    buckets: dict[str, dict] = {}
    sample_png: Path | None = None
    total_img = 0
    total_aud = 0

    stack: list[tuple[str, str]] = [(str(asset_root), ".")]
    while stack:
        dir_str, rel_folder = stack.pop()
        try:
            with os.scandir(dir_str) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith("."):
                        continue
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue
                    if is_dir:
                        if name == skip_name and os.path.realpath(entry.path) == resolved_skip:
                            continue
                        sub_rel = name if rel_folder == "." else f"{rel_folder}/{name}"
                        stack.append((entry.path, sub_rel))
                        continue
                    dot = name.rfind(".")
                    if dot == -1:
                        continue
                    ext = name[dot:].lower()
                    if ext not in ALL_EXT_MAP:
                        continue
                    is_img = ext in IMAGE_EXT_MAP
                    if is_img and sample_png is None:
                        sample_png = Path(entry.path)
                    if is_img:
                        total_img += 1
                    else:
                        total_aud += 1
                    row = buckets.get(rel_folder)
                    if row is None:
                        cat = "img" if (is_img or rel_folder.startswith("img")) else "audio"
                        row = buckets[rel_folder] = {
                            "path": rel_folder,
                            "category": cat,
                            "image_count": 0,
                            "audio_count": 0,
                            "total_count": 0,
                        }
                    if is_img:
                        row["image_count"] += 1
                    else:
                        row["audio_count"] += 1
                    row["total_count"] += 1
        except OSError:
            continue

    key, source = detect_encryption_key(asset_root, sample_png=sample_png)

    folders = sorted(
        buckets.values(),
        key=lambda r: (0 if r["category"] == "img" else 1, r["path"].lower()),
    )

    return {
        "supported": True,
        "engine_variant": variant,
        "game_root": str(game_root),
        "asset_root": str(asset_root),
        "output_subdir": safe_sub,
        "output_dir": str(out_dir),
        "output_exists": out_dir.is_dir(),
        "encryption_key": key,
        "key_source": source,
        "image_count": total_img,
        "audio_count": total_aud,
        "total_count": total_img + total_aud,
        "folders": folders,
    }


def decrypt_folders(
    game_path: str | Path,
    folders: list[str] | None = None,
    images_only: bool = False,
    output_subdir: str = DEFAULT_OUTPUT_SUBDIR,
    overwrite: bool = False,
    ignore_fake_header: bool = False,
    custom_key: str = "",
) -> dict:
    """Decrypt encrypted RPG Maker files for the chosen folders into ``<game>/<output_subdir>/``."""
    game_root, asset_root, variant = resolve_roots(game_path)
    if game_root is None or asset_root is None:
        return {
            "ok": False,
            "message": "RPG Maker MV/MZ game directory not found.",
            "output_dir": "",
            "decrypted": 0,
            "skipped": 0,
            "failed": 0,
            "folders_processed": 0,
            "logs": [],
        }

    safe_sub = sanitize_output_subdir(output_subdir)
    out_dir = game_root / safe_sub
    selected_set = {f.strip().strip("/") for f in (folders or []) if f and f.strip()}

    # Collect matching files first so we can also auto-recover the key if needed.
    matched: list[tuple[Path, str, bool]] = []
    sample_png: Path | None = None
    if selected_set:
        resolved_asset = os.path.realpath(str(asset_root))
        resolved_skip = os.path.realpath(str(out_dir))
        for norm_rel in sorted(selected_set):
            target_dir = asset_root if norm_rel == "." else (asset_root / norm_rel)
            if not target_dir.is_dir():
                continue
            real_target = os.path.realpath(str(target_dir))
            if real_target != resolved_asset and not real_target.startswith(resolved_asset + os.sep):
                continue
            if real_target == resolved_skip or real_target.startswith(resolved_skip + os.sep):
                continue
            rel_folder = "." if real_target == resolved_asset else os.path.relpath(real_target, resolved_asset).replace(os.sep, "/")
            try:
                with os.scandir(target_dir) as it:
                    files = []
                    for entry in it:
                        name = entry.name
                        if name.startswith("."):
                            continue
                        try:
                            if entry.is_dir(follow_symlinks=False):
                                continue
                        except OSError:
                            continue
                        dot = name.rfind(".")
                        if dot == -1:
                            continue
                        ext = name[dot:].lower()
                        if ext in ALL_EXT_MAP:
                            files.append((name, entry.path, ext in IMAGE_EXT_MAP))
            except OSError:
                continue
            files.sort(key=lambda item: item[0])
            for _, fpath_str, is_img in files:
                fpath = Path(fpath_str)
                if is_img and sample_png is None:
                    sample_png = fpath
                if images_only and not is_img:
                    continue
                matched.append((fpath, rel_folder, is_img))
    else:
        for fpath, rel_folder, is_img in _iter_encrypted_files(asset_root, skip_dir=out_dir):
            if is_img and sample_png is None:
                sample_png = fpath
            if images_only and not is_img:
                continue
            matched.append((fpath, rel_folder, is_img))

    if not matched:
        return {
            "ok": True,
            "message": "No matching encrypted files found in the selected folder(s).",
            "output_dir": str(out_dir),
            "decrypted": 0,
            "skipped": 0,
            "failed": 0,
            "folders_processed": 0,
            "logs": ["No encrypted files matched the current selection."],
        }

    hex_key = custom_key.strip()
    if hex_key and not _HEX_KEY_RE.match(hex_key):
        return {
            "ok": False,
            "message": "Custom encryption key must be 32 hexadecimal characters.",
            "output_dir": str(out_dir),
            "decrypted": 0,
            "skipped": 0,
            "failed": 0,
            "folders_processed": 0,
            "logs": [],
        }
    if not hex_key:
        if sample_png is None and selected_set:
            for fpath, _rel, is_img in _iter_encrypted_files(asset_root, skip_dir=out_dir):
                if is_img:
                    sample_png = fpath
                    break
        hex_key, _src = detect_encryption_key(asset_root, sample_png=sample_png)

    decrypted = 0
    skipped = 0
    failed = 0
    per_folder: dict[str, list[int]] = {}
    errors: list[str] = []
    created_dirs: set[Path] = set()

    for fpath, rel_folder, _is_img in matched:
        counts = per_folder.setdefault(rel_folder, [0, 0, 0])  # [dec, skip, fail]
        ext = fpath.suffix.lower()
        out_ext = ALL_EXT_MAP[ext]
        rel_dir = Path() if rel_folder == "." else Path(rel_folder)
        dest_dir = out_dir / rel_dir
        dest_file = dest_dir / (fpath.stem + out_ext)

        if dest_file.is_file() and not overwrite:
            skipped += 1
            counts[1] += 1
            continue

        try:
            if dest_dir not in created_dirs:
                dest_dir.mkdir(parents=True, exist_ok=True)
                created_dirs.add(dest_dir)
            decrypt_file(
                fpath,
                dest_file,
                ext=ext,
                hex_key=hex_key,
                ignore_fake_header=ignore_fake_header,
            )
            decrypted += 1
            counts[0] += 1
        except Exception as exc:
            failed += 1
            counts[2] += 1
            if len(errors) < 20:
                errors.append(f"ERROR {rel_folder}/{fpath.name}: {exc}")

    logs: list[str] = [f"Output: {out_dir}"]
    for folder, (d_cnt, s_cnt, f_cnt) in sorted(per_folder.items()):
        line = f"{folder}: {d_cnt} decrypted"
        if s_cnt:
            line += f", {s_cnt} skipped"
        if f_cnt:
            line += f", {f_cnt} failed"
        logs.append(line)
    logs.extend(errors)

    msg = f"Decrypted {decrypted} file(s) across {len(per_folder)} folder(s) into {safe_sub}/"
    if skipped:
        msg += f" ({skipped} skipped)"
    if failed:
        msg += f" ({failed} failed)"

    return {
        "ok": failed == 0 or decrypted > 0,
        "message": msg,
        "engine_variant": variant,
        "output_dir": str(out_dir),
        "decrypted": decrypted,
        "skipped": skipped,
        "failed": failed,
        "folders_processed": len(per_folder),
        "logs": logs,
    }
