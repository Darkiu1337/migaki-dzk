"""Per-game save detection, atomic ZIP snapshots with SHA-256 manifest, and safe restore (E2)."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import zipfile

from . import detect, library, paths, prefix, process, upgrade

MAX_SNAPSHOT_FILES = 20_000
MAX_SNAPSHOT_BYTES = 512 * 1024 * 1024  # 512 MiB
_RENPY_SAVEDIR_RE = re.compile(r'config\.save_directory\s*=\s*["\']([^"\'\r\n]+)["\']')
_SNAPSHOT_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,160}\.zip")


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _real(path: str) -> str:
    return os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(path))))


def _is_within(child: str, root: str) -> bool:
    rc = _real(child)
    rr = _real(root)
    return rc == rr or rc.startswith(rr + os.sep)


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _collect_dir(base_dir: str, limit_bytes: int = MAX_SNAPSHOT_BYTES) -> tuple[list[str], int]:
    if not base_dir or not os.path.isdir(base_dir) or os.path.islink(base_dir):
        return [], 0
    files: list[str] = []
    total = 0
    for root, dirs, fnames in os.walk(base_dir, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
        for fn in sorted(fnames):
            full = os.path.join(root, fn)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            if total + sz > limit_bytes or len(files) >= MAX_SNAPSHOT_FILES:
                return [], -1
            files.append(os.path.relpath(full, base_dir))
            total += sz
    return files, total


def _renpy_save_dir_name(game_folder: str) -> str:
    if not game_folder or not os.path.isdir(game_folder):
        return ""
    opts = os.path.join(game_folder, "game", "options.rpy")
    if os.path.isfile(opts) and not os.path.islink(opts):
        try:
            with open(opts, encoding="utf-8", errors="replace") as f:
                text = f.read(256 * 1024)
            m = _RENPY_SAVEDIR_RE.search(text)
            if m:
                val = m.group(1).strip()
                if val and "/" not in val and "\\" not in val and ".." not in val:
                    return val
        except OSError:
            pass
    return os.path.basename(game_folder.rstrip(os.sep))


def _unity_app_info(game_folder: str) -> tuple[str, str]:
    if not game_folder or not os.path.isdir(game_folder):
        return "", ""
    try:
        entries = sorted(os.listdir(game_folder))
    except OSError:
        return "", ""
    for name in entries:
        if not name.endswith("_Data"):
            continue
        info_path = os.path.join(game_folder, name, "app.info")
        if os.path.isfile(info_path) and not os.path.islink(info_path):
            try:
                with open(info_path, encoding="utf-8", errors="replace") as f:
                    lines = [ln.strip() for ln in f.read(4096).splitlines()]
                if len(lines) >= 2 and lines[0] and lines[1]:
                    if any(sep in v or ".." in v for v in lines[:2] for sep in ("/", "\\")):
                        continue
                    return lines[0], lines[1]
            except OSError:
                continue
    return "", ""


def _allowed_roots_for_game(gid: str, game: dict, *, config: dict | None = None) -> list[str]:
    roots: list[str] = []
    runner = str(game.get("runner") or "proton")
    path = str(game.get("path") or "").strip()
    folder = detect.game_folder_for(runner, path) if path else ""
    if folder:
        roots.append(_real(folder))
    renpy_name = _renpy_save_dir_name(folder)
    if renpy_name:
        roots.append(_real(os.path.join(os.path.expanduser("~/.renpy"), renpy_name)))
        if runner == "proton":
            pfx = prefix.resolve_prefix(gid, game, config=config)["path"]
            roots.append(_real(os.path.join(pfx, "drive_c", "users", "steamuser", "AppData", "Roaming", "RenPy", renpy_name)))
    if runner == "proton" and folder:
        company, product = _unity_app_info(folder)
        if company and product:
            pfx = prefix.resolve_prefix(gid, game, config=config)["path"]
            roots.append(_real(os.path.join(pfx, "drive_c", "users", "steamuser", "AppData", "LocalLow", company, product)))
    custom = str(game.get("save_path") or "").strip()
    if custom:
        roots.append(_real(os.path.expanduser(custom)))
    return roots


def detect_all_saves(gid: str, game: dict, *, config: dict | None = None) -> dict:
    """Detect in-folder and external save directories (Ren'Py, Unity/Proton, custom `save_path`)."""
    runner = str((game or {}).get("runner") or "proton")
    path = str((game or {}).get("path") or "").strip()
    custom_path = str((game or {}).get("save_path") or "").strip()
    game_folder = detect.game_folder_for(runner, path) if path else ""
    real_game_folder = _real(game_folder) if (game_folder and os.path.isdir(game_folder)) else ""

    locations: list[dict] = []
    seen_files: set[tuple[str, str]] = set()
    seen_dirs: set[str] = set()
    total_files = 0
    total_bytes = 0

    def _add_loc(loc_id: str, kind: str, abs_dir: str, rel_files: list[str] | None = None) -> None:
        nonlocal total_files, total_bytes
        if not abs_dir or not os.path.isdir(abs_dir) or os.path.islink(abs_dir):
            return
        real_dir = _real(abs_dir)
        if rel_files is None and real_dir in seen_dirs:
            return
        if rel_files is None:
            files, sz = _collect_dir(abs_dir)
            if sz < 0 or not files:
                return
            kept_files = []
            for rel in files:
                key = (real_dir, rel.replace("\\", "/"))
                if key not in seen_files:
                    seen_files.add(key)
                    kept_files.append(rel)
            files = kept_files
            if not files:
                return
            seen_dirs.add(real_dir)
        else:
            files = []
            sz = 0
            for rel in rel_files:
                key = (real_dir, rel.replace("\\", "/"))
                if key in seen_files:
                    continue
                full = os.path.join(abs_dir, rel)
                if os.path.islink(full) or not os.path.isfile(full):
                    continue
                try:
                    fsz = os.path.getsize(full)
                except OSError:
                    continue
                seen_files.add(key)
                files.append(rel)
                sz += fsz
            if not files:
                return
        loc_entry = {
            "id": loc_id,
            "kind": kind,
            "path": os.path.normpath(os.path.abspath(abs_dir)),
            "files": files,
            "count": len(files),
            "bytes": sz,
        }
        if loc_id.startswith("in-") and real_game_folder and _is_within(real_dir, real_game_folder):
            rel_dir = os.path.relpath(real_dir, real_game_folder).replace("\\", "/")
            loc_entry["rel_to_game"] = "." if rel_dir == "." else rel_dir
        locations.append(loc_entry)
        total_files += len(files)
        total_bytes += sz

    # 1. Custom save_path (highest priority when explicitly configured).
    if custom_path:
        expanded = os.path.expanduser(custom_path)
        _add_loc("custom", "custom", expanded)

    # 2. In-folder saves (reuse core/upgrade.py).
    if game_folder and os.path.isdir(game_folder):
        in_res = upgrade.detect_folder_saves(game_folder, runner)
        for idx, loc in enumerate(in_res.get("locations") or []):
            rel_src = str(loc.get("rel_src") or "")
            abs_dir = os.path.join(game_folder, rel_src) if rel_src else game_folder
            loc_id = f"in-{loc.get('kind', 'save')}-{idx}"
            _add_loc(loc_id, str(loc.get("kind") or "generic"), abs_dir, rel_files=list(loc.get("files") or []))

    # 3. External Ren'Py saves (~/.renpy/<dir> and Proton AppData/Roaming/RenPy/<dir>).
    renpy_name = _renpy_save_dir_name(game_folder)
    if renpy_name:
        _add_loc("renpy-linux", "renpy_linux", os.path.join(os.path.expanduser("~/.renpy"), renpy_name))
        if runner == "proton":
            pfx = prefix.resolve_prefix(gid, game, config=config)["path"]
            _add_loc(
                "renpy-proton",
                "renpy_proton",
                os.path.join(pfx, "drive_c", "users", "steamuser", "AppData", "Roaming", "RenPy", renpy_name),
            )

    # 4. External Unity saves inside Proton prefix (AppData/LocalLow/<company>/<product>).
    if runner == "proton" and game_folder:
        company, product = _unity_app_info(game_folder)
        if company and product:
            pfx = prefix.resolve_prefix(gid, game, config=config)["path"]
            _add_loc(
                "unity-proton",
                "unity_proton",
                os.path.join(pfx, "drive_c", "users", "steamuser", "AppData", "LocalLow", company, product),
            )

    primary_dir = locations[0]["path"] if locations else (os.path.expanduser(custom_path) if custom_path else "")
    return {
        "ok": True,
        "gid": library.sanitize_id(gid, "game"),
        "locations": locations,
        "total_files": total_files,
        "total_bytes": total_bytes,
        "primary_dir": primary_dir,
        "save_path": custom_path,
    }


def snapshots_dir_for(gid: str, backup_root: str | Path | None = None) -> Path:
    root = Path(backup_root) if backup_root else Path(paths.BACKUPS_DIR)
    return root / "save-snapshots" / library.sanitize_id(gid, "game")


def _clean_rel_parts(name: str) -> list[str]:
    norm = str(name or "").replace("\\", "/")
    if norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
        raise ValueError(f"Absolute path rejected in snapshot: {name!r}")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"Unsafe path traversal rejected in snapshot: {name!r}")
    return parts


def create_snapshot(
    gid: str,
    game: dict,
    label: str = "",
    *,
    kind: str = "manual",
    backup_root: str | Path | None = None,
    config: dict | None = None,
) -> dict:
    """Create an atomic ZIP snapshot containing detected saves and a SHA-256 `manifest.json`."""
    detected = detect_all_saves(gid, game, config=config)
    if detected["total_files"] == 0:
        return {"ok": False, "skipped": True, "error": "No save files detected."}

    snap_dir = snapshots_dir_for(gid, backup_root)
    snap_dir.mkdir(parents=True, exist_ok=True)
    now = _utc_now()
    stamp = now.strftime("%Y%m%d-%H%M%S")
    clean_label = str(label or "").strip()[:64]
    slug = library.slugify(clean_label or kind or "snapshot")[:48]
    snap_name = f"{stamp}-{slug}.zip"
    dest = snap_dir / snap_name
    n = 2
    while dest.exists():
        snap_name = f"{stamp}-{slug}-{n}.zip"
        dest = snap_dir / snap_name
        n += 1

    cat = game.get("catalog") if isinstance(game.get("catalog"), dict) else {}
    manifest_locs: list[dict] = []
    total_files = 0
    total_bytes = 0

    fd, tmp_path = tempfile.mkstemp(prefix=".migaki-snap-", suffix=".zip", dir=str(snap_dir))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for loc in detected["locations"]:
                base = loc["path"]
                loc_files: list[dict] = []
                for rel in loc["files"]:
                    full = os.path.join(base, rel)
                    if os.path.islink(full) or not os.path.isfile(full):
                        continue
                    rel_posix = rel.replace("\\", "/")
                    parts = _clean_rel_parts(rel_posix)
                    arcname = f"files/{loc['id']}/{'/'.join(parts)}"
                    sz = os.path.getsize(full)
                    digest = _sha256_file(full)
                    zf.write(full, arcname=arcname)
                    loc_files.append({"rel": "/".join(parts), "size": sz, "sha256": digest, "arcname": arcname})
                    total_files += 1
                    total_bytes += sz
                if loc_files:
                    mloc = {
                        "id": loc["id"],
                        "kind": loc["kind"],
                        "path": base,
                        "files": loc_files,
                    }
                    if loc.get("rel_to_game"):
                        mloc["rel_to_game"] = loc["rel_to_game"]
                    manifest_locs.append(mloc)
            manifest = {
                "schema_version": 1,
                "id": snap_name,
                "gid": library.sanitize_id(gid, "game"),
                "game_name": str(game.get("name") or gid),
                "label": clean_label or kind,
                "kind": kind,
                "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "installed_version": str(cat.get("installed_version") or "").strip(),
                "total_files": total_files,
                "total_bytes": total_bytes,
                "locations": manifest_locs,
            }
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp_path, dest)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise

    return {
        "ok": True,
        "id": snap_name,
        "path": str(dest),
        "label": manifest["label"],
        "kind": kind,
        "created_at": manifest["created_at"],
        "total_files": total_files,
        "total_bytes": total_bytes,
    }


def list_snapshots(gid: str, *, backup_root: str | Path | None = None) -> list[dict]:
    """List valid snapshots for *gid*, newest first."""
    snap_dir = snapshots_dir_for(gid, backup_root)
    if not snap_dir.is_dir():
        return []
    out: list[dict] = []
    for entry in snap_dir.iterdir():
        if not entry.is_file() or entry.is_symlink() or not entry.name.endswith(".zip"):
            continue
        try:
            with zipfile.ZipFile(entry, "r") as zf:
                manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            if not isinstance(manifest, dict):
                continue
            out.append({
                "id": entry.name,
                "label": str(manifest.get("label") or entry.stem),
                "kind": str(manifest.get("kind") or "manual"),
                "created_at": str(manifest.get("created_at") or ""),
                "installed_version": str(manifest.get("installed_version") or ""),
                "total_files": int(manifest.get("total_files") or 0),
                "total_bytes": int(manifest.get("total_bytes") or 0),
                "zip_bytes": entry.stat().st_size,
            })
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            continue
    out.sort(key=lambda s: (s["created_at"], s["id"]), reverse=True)
    return out


def _resolve_snapshot_file(gid: str, snapshot_id: str, backup_root: str | Path | None = None) -> Path:
    sid = str(snapshot_id or "").strip()
    if not _SNAPSHOT_ID_RE.fullmatch(sid) or ".." in sid or "/" in sid or "\\" in sid:
        raise ValueError("Invalid snapshot ID.")
    snap_dir = snapshots_dir_for(gid, backup_root)
    target = snap_dir / sid
    if target.is_symlink() or not target.is_file():
        raise ValueError("Snapshot not found.")
    if not _is_within(str(target), str(snap_dir)):
        raise ValueError("Snapshot path escapes backup directory.")
    return target


def restore_snapshot(
    gid: str,
    game: dict,
    snapshot_id: str,
    *,
    backup_root: str | Path | None = None,
    config: dict | None = None,
    check_running: bool = True,
) -> dict:
    """Safely restore a snapshot after creating an automatic `pre-restore` backup."""
    if check_running:
        tok = process.stray_token(game) if isinstance(game, dict) else ""
        if tok and process.find_strays(tok):
            return {"ok": False, "error": "Stop the game before restoring saves."}

    try:
        zip_path = _resolve_snapshot_file(gid, snapshot_id, backup_root=backup_root)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    allowed_roots = _allowed_roots_for_game(gid, game, config=config)
    runner = str((game or {}).get("runner") or "proton")
    game_path = str((game or {}).get("path") or "").strip()
    cur_game_folder = detect.game_folder_for(runner, game_path) if game_path else ""
    cur_game_real = _real(cur_game_folder) if (cur_game_folder and os.path.isdir(cur_game_folder)) else ""

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_SNAPSHOT_FILES + 1:
                return {"ok": False, "error": "Snapshot contains too many entries."}
            total_size = 0
            for info in infos:
                _clean_rel_parts(info.filename)
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    return {"ok": False, "error": "Symlink entry rejected in snapshot."}
                total_size += info.file_size
                if total_size > MAX_SNAPSHOT_BYTES:
                    return {"ok": False, "error": "Snapshot exceeds size limit."}

            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            if not isinstance(manifest, dict) or not isinstance(manifest.get("locations"), list):
                return {"ok": False, "error": "Invalid snapshot manifest."}

            # Pre-validate every destination, enforce real decompressed byte cap, and require 64-hex SHA-256.
            staged: list[tuple[str, bytes]] = []
            seen_arcnames: set[str] = set()
            read_total = 0
            sha_re = re.compile(r"[0-9a-f]{64}")
            for loc in manifest["locations"]:
                if not isinstance(loc, dict):
                    return {"ok": False, "error": "Invalid location in snapshot manifest."}
                dest_base = str(loc.get("path") or "").strip()
                if not dest_base or not any(_is_within(dest_base, root) for root in allowed_roots):
                    remapped = ""
                    rel_to_game = str(loc.get("rel_to_game") or "").strip()
                    if rel_to_game and cur_game_real:
                        if rel_to_game == ".":
                            cand = cur_game_real
                        else:
                            rel_parts = _clean_rel_parts(rel_to_game)
                            cand = os.path.join(cur_game_real, *rel_parts)
                        if _is_within(cand, cur_game_real) and not os.path.islink(cand):
                            remapped = cand
                    if remapped:
                        dest_base = remapped
                    else:
                        return {"ok": False, "error": f"Restore destination outside allowed game roots: {dest_base}"}
                for fmeta in (loc.get("files") or []):
                    rel = str(fmeta.get("rel") or "")
                    arcname = str(fmeta.get("arcname") or "")
                    want_sha = str(fmeta.get("sha256") or "").strip().lower()
                    if not sha_re.fullmatch(want_sha):
                        return {"ok": False, "error": f"Missing or invalid checksum for {rel}"}
                    parts = _clean_rel_parts(rel)
                    _clean_rel_parts(arcname)
                    if arcname in seen_arcnames:
                        return {"ok": False, "error": f"Duplicate archive entry in manifest: {arcname}"}
                    seen_arcnames.add(arcname)
                    target = os.path.join(_real(dest_base), *parts)
                    if not _is_within(target, dest_base):
                        return {"ok": False, "error": f"Restore entry escapes destination: {rel}"}
                    if os.path.islink(target):
                        return {"ok": False, "error": f"Refusing to overwrite symlink: {rel}"}
                    with zf.open(arcname, "r") as zsrc:
                        chunks = []
                        while True:
                            chunk = zsrc.read(1024 * 1024)
                            if not chunk:
                                break
                            read_total += len(chunk)
                            if read_total > MAX_SNAPSHOT_BYTES:
                                return {"ok": False, "error": "Snapshot exceeds size limit."}
                            chunks.append(chunk)
                        data = b"".join(chunks)
                    if hashlib.sha256(data).hexdigest() != want_sha:
                        return {"ok": False, "error": f"Checksum mismatch for {rel}"}
                    staged.append((target, data))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        return {"ok": False, "error": f"Invalid snapshot archive: {exc}"}

    if not staged:
        return {"ok": False, "error": "Snapshot contains no restorable files."}

    # Automatic pre-restore safety backup.
    pre_res = create_snapshot(gid, game, label="pre-restore", kind="pre-restore",
                              backup_root=backup_root, config=config)
    if not pre_res.get("ok") and not pre_res.get("skipped"):
        return {"ok": False, "error": str(pre_res.get("error") or "Pre-restore backup failed.")}
    pre_id = pre_res.get("id", "") if pre_res.get("ok") else ""

    restored = 0
    for target, data in staged:
        parent = os.path.dirname(target)
        os.makedirs(parent, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".migaki-restore-", dir=parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, target)
            restored += 1
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    return {
        "ok": True,
        "id": snapshot_id,
        "restored": restored,
        "pre_restore_id": pre_id,
    }


def delete_snapshot(gid: str, snapshot_id: str, *, backup_root: str | Path | None = None) -> dict:
    try:
        zip_path = _resolve_snapshot_file(gid, snapshot_id, backup_root=backup_root)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    try:
        zip_path.unlink()
    except OSError as exc:
        return {"ok": False, "error": f"Could not delete snapshot: {exc}"}
    return {"ok": True, "id": snapshot_id}
