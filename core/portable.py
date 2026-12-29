"""Portable library export/import (`.migaki.zip` and CSV) with strict secret exclusion (E5)."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import zipfile

from . import library, paths, store

MAX_IMPORT_ENTRIES = 20_000
MAX_IMPORT_BYTES = 200 * 1024 * 1024  # 200 MiB
ALLOWED_COVER_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".bmp"})

# Explicit allowlist of non-sensitive config keys allowed in portable archives.
# Session cookies, tokens, and machine-local paths are NEVER exported.
CONFIG_EXPORT_WHITELIST = frozenset({
    "language",
    "theme_mode",
    "gui_font",
    "wow64",
    "wayland",
    "download_backend",
    "catalog_auto_enrich",
    "auto_check_updates",
})

CSV_FIELDS = (
    "gid", "name", "runner", "archived", "user_status", "dev_status",
    "rating", "favorite", "installed_version", "latest_version",
    "developer", "tags", "sources",
)


def _clean_rel_parts(name: str) -> list[str]:
    norm = str(name or "").replace("\\", "/")
    if norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
        raise ValueError(f"Absolute path rejected in archive: {name!r}")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"Unsafe path traversal rejected in archive: {name!r}")
    return parts


def _filtered_config(cfg: dict) -> dict:
    if not isinstance(cfg, dict):
        return {}
    return {k: v for k, v in cfg.items() if k in CONFIG_EXPORT_WHITELIST}


def export_library(
    out_path: str,
    *,
    include_covers: bool = False,
    fmt: str = "zip",
) -> dict:
    """Export library metadata to a secret-free `.migaki.zip` or `.csv` file."""
    target = os.path.abspath(os.path.expanduser(str(out_path or "").strip()))
    if not target:
        return {"ok": False, "error": "Provide an output file path."}
    parent = os.path.dirname(target) or "."
    os.makedirs(parent, exist_ok=True)

    games = store.load_games()
    eff_fmt = str(fmt or "zip").strip().lower()
    if eff_fmt == "csv" or (eff_fmt == "auto" and target.lower().endswith(".csv")):
        fd, tmp = tempfile.mkstemp(prefix=".migaki-export-", suffix=".csv", dir=parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
                writer.writeheader()
                for gid in sorted(games.keys()):
                    g = games.get(gid)
                    if not isinstance(g, dict):
                        continue
                    cat = g.get("catalog") if isinstance(g.get("catalog"), dict) else {}
                    srcs = [
                        str(s.get("url") or f"{s.get('provider')}:{s.get('id')}")
                        for s in (cat.get("sources") or [])
                        if isinstance(s, dict)
                    ]
                    tags = [str(t) for t in (cat.get("tags") or []) if str(t).strip()]
                    writer.writerow({
                        "gid": gid,
                        "name": str(g.get("name") or gid),
                        "runner": str(g.get("runner") or ""),
                        "archived": str(cat.get("archived") or "0"),
                        "user_status": str(cat.get("user_status") or "none"),
                        "dev_status": str(cat.get("dev_status") or "unknown"),
                        "rating": str(cat.get("rating") or 0),
                        "favorite": str(cat.get("favorite") or "0"),
                        "installed_version": str(cat.get("installed_version") or ""),
                        "latest_version": str(cat.get("latest_version") or ""),
                        "developer": str(cat.get("developer") or ""),
                        "tags": "; ".join(tags),
                        "sources": "; ".join(srcs),
                    })
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return {"ok": True, "path": target, "format": "csv", "game_count": len(games), "covers_count": 0}

    upscale_doc = store.load_json(paths.UPSCALE_JSON, {"games": {}})
    if not isinstance(upscale_doc, dict):
        upscale_doc = {"games": {}}
    safe_cfg = _filtered_config(store.load_config())
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    covers_added = 0
    fd, tmp = tempfile.mkstemp(prefix=".migaki-export-", suffix=".zip", dir=parent)
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("games.json", json.dumps({"games": games}, ensure_ascii=False, indent=2) + "\n")
            zf.writestr("upscale.json", json.dumps(upscale_doc, ensure_ascii=False, indent=2) + "\n")
            zf.writestr("config.json", json.dumps(safe_cfg, ensure_ascii=False, indent=2) + "\n")
            if include_covers and os.path.isdir(paths.COVERS_DIR):
                covers_root = Path(paths.COVERS_DIR)
                for entry in sorted(covers_root.iterdir()):
                    if entry.is_file() and not entry.is_symlink():
                        zf.write(entry, arcname=f"covers/{entry.name}")
                        covers_added += 1
            manifest = {
                "schema_version": 1,
                "exported_at": now_iso,
                "game_count": len(games),
                "include_covers": bool(include_covers),
                "covers_count": covers_added,
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return {
        "ok": True,
        "path": target,
        "format": "zip",
        "game_count": len(games),
        "covers_count": covers_added,
    }


def _validate_imported_entry(gid: str, entry) -> tuple[dict | None, str]:
    id_err = library.validate_id(gid)
    if id_err:
        return None, f"{gid}: {id_err}"
    if not isinstance(entry, dict):
        return None, f"{gid}: entry must be an object."
    name = entry.get("name")
    if not isinstance(name, str) or not name.strip() or library._has_control(name):
        return None, f"{gid}: missing or invalid 'name'."
    runner = entry.get("runner")
    if runner not in library.RUNNERS:
        return None, f"{gid}: missing or invalid 'runner'."
    raw_path = entry.get("path", "")
    if raw_path is not None and (not isinstance(raw_path, str) or library._has_control(raw_path)):
        return None, f"{gid}.path: must be a single-line string without control characters."
    cleaned = {}
    for k, v in entry.items():
        if k == "translate":
            continue
        err = library.validate_field(k, v)
        if err:
            return None, f"{gid}.{k}: {err}"
        cleaned[k] = library.normalize_field(k, v)
    return cleaned, ""


def _read_zip_entry_bounded(zf: zipfile.ZipFile, name: str, limit_remaining: int) -> bytes:
    with zf.open(name, "r") as src_f:
        chunks = []
        read_len = 0
        while True:
            chunk = src_f.read(min(1024 * 1024, max(1, limit_remaining - read_len + 1)))
            if not chunk:
                break
            read_len += len(chunk)
            if read_len > limit_remaining:
                raise ValueError("Archive exceeds safety size limit.")
            chunks.append(chunk)
        return b"".join(chunks)


def import_library(in_path: str, *, mode: str = "merge", dry_run: bool = True) -> dict:
    """Validate and optionally import a `.migaki.zip` bundle (`merge` or `replace`)."""
    eff_mode = str(mode or "merge").strip().lower()
    if eff_mode not in ("merge", "replace"):
        return {"ok": False, "error": "Import mode must be 'merge' or 'replace'."}
    src = os.path.abspath(os.path.expanduser(str(in_path or "").strip()))
    if not src or not os.path.isfile(src):
        return {"ok": False, "error": f"Archive not found: {in_path}"}

    cover_entries: list[tuple[str, str]] = []
    try:
        with zipfile.ZipFile(src, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_IMPORT_ENTRIES:
                return {"ok": False, "error": "Archive has too many files."}
            total = 0
            for info in infos:
                parts = _clean_rel_parts(info.filename)
                if stat.S_ISLNK(info.external_attr >> 16):
                    return {"ok": False, "error": f"Symlink rejected in archive: {info.filename}"}
                total += info.file_size
                if total > MAX_IMPORT_BYTES:
                    return {"ok": False, "error": "Archive exceeds safety size limit."}
                if len(parts) == 2 and parts[0] == "covers" and not info.is_dir():
                    ext = os.path.splitext(parts[1])[1].lower()
                    if ext in ALLOWED_COVER_EXTS:
                        cover_entries.append((info.filename, parts[1]))

            if "games.json" not in zf.namelist():
                return {"ok": False, "error": "Archive is missing games.json."}
            bytes_left = MAX_IMPORT_BYTES
            raw_games = _read_zip_entry_bounded(zf, "games.json", bytes_left)
            bytes_left -= len(raw_games)
            games_doc = json.loads(raw_games.decode("utf-8"))
            if not isinstance(games_doc, dict) or not isinstance(games_doc.get("games"), dict):
                return {"ok": False, "error": "games.json inside archive must be an object with 'games'."}
            upscale_doc = {"games": {}}
            if "upscale.json" in zf.namelist():
                raw_up = _read_zip_entry_bounded(zf, "upscale.json", bytes_left)
                bytes_left -= len(raw_up)
                parsed_up = json.loads(raw_up.decode("utf-8"))
                if isinstance(parsed_up, dict) and isinstance(parsed_up.get("games"), dict):
                    upscale_doc = parsed_up
            imported_cfg = {}
            if "config.json" in zf.namelist():
                raw_cfg = _read_zip_entry_bounded(zf, "config.json", bytes_left)
                bytes_left -= len(raw_cfg)
                parsed_cfg = json.loads(raw_cfg.decode("utf-8"))
                if isinstance(parsed_cfg, dict):
                    imported_cfg = _filtered_config(parsed_cfg)

            valid_games: dict[str, dict] = {}
            warnings: list[str] = []
            skipped = 0
            for gid, entry in games_doc["games"].items():
                cleaned, err = _validate_imported_entry(str(gid), entry)
                if err:
                    skipped += 1
                    warnings.append(err)
                    continue
                valid_games[str(gid)] = cleaned

            if eff_mode == "replace" and not valid_games and (skipped > 0 or games_doc["games"]):
                return {"ok": False, "error": "Archive contains no valid games; refusing to replace library."}

            cur_games = store.load_games()
            if eff_mode == "replace":
                added = sum(1 for g in valid_games if g not in cur_games)
                updated = sum(1 for g in valid_games if g in cur_games)
            else:
                added = sum(1 for g in valid_games if g not in cur_games)
                updated = sum(1 for g in valid_games if g in cur_games and cur_games[g] != valid_games[g])

            if not dry_run:
                # Stage and validate all cover bytes before mutating JSON stores on disk.
                staged_covers: list[tuple[str, bytes]] = []
                if cover_entries:
                    for arcname, fname in cover_entries:
                        dest = os.path.join(paths.COVERS_DIR, fname)
                        if os.path.islink(dest):
                            continue
                        if eff_mode == "merge" and os.path.isfile(dest):
                            continue
                        data = _read_zip_entry_bounded(zf, arcname, bytes_left)
                        bytes_left -= len(data)
                        staged_covers.append((dest, data))

                def _apply_games(games: dict) -> None:
                    if eff_mode == "replace":
                        games.clear()
                    for gid, entry in valid_games.items():
                        games[gid] = entry

                store.mutate_games(_apply_games, backup=True)

                if upscale_doc.get("games"):
                    def _apply_up(doc: dict) -> None:
                        if not isinstance(doc.get("games"), dict):
                            doc["games"] = {}
                        if eff_mode == "replace":
                            doc["games"].clear()
                        for gid, val in upscale_doc["games"].items():
                            if gid in valid_games and isinstance(val, dict):
                                doc["games"][gid] = val

                    store.mutate_json(paths.UPSCALE_JSON, _apply_up, {"games": {}}, backup=True)

                if imported_cfg:
                    def _apply_cfg(cfg: dict) -> None:
                        for k, v in imported_cfg.items():
                            if k in CONFIG_EXPORT_WHITELIST:
                                cfg[k] = v

                    store.mutate_config(_apply_cfg, backup=True)

                if staged_covers:
                    os.makedirs(paths.COVERS_DIR, exist_ok=True)
                    for dest, data in staged_covers:
                        fd, tmp_cov = tempfile.mkstemp(prefix=".migaki-cov-", dir=paths.COVERS_DIR)
                        try:
                            with os.fdopen(fd, "wb") as dst_f:
                                dst_f.write(data)
                            os.replace(tmp_cov, dest)
                        except BaseException:
                            try:
                                os.unlink(tmp_cov)
                            except OSError:
                                pass
                            raise

            return {
                "ok": True,
                "path": src,
                "mode": eff_mode,
                "dry_run": bool(dry_run),
                "added": added,
                "updated": updated,
                "skipped": skipped,
                "covers_count": len(cover_entries),
                "warnings": warnings[:20],
            }
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": f"Invalid backup archive: {exc}"}
