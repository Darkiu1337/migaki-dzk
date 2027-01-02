"""End-to-end game update orchestrator: download -> safe extract -> save migration -> swap."""
from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tarfile
import threading
import uuid
import zipfile

from . import catalog_local, detect, downloader, f95_downloads, process, store, upgrade

MAX_ENTRIES = 100_000
MAX_BYTES = 30 * 1024 * 1024 * 1024  # 30 GiB

_IGNORED_ROOT_NAMES = frozenset({"__macosx", ".ds_store", "thumbs.db"})
_SEVENZ_PCT_RE = re.compile(r"(\d{1,3})%")


def _clean_rel_parts(name: str) -> list[str]:
    norm = str(name or "").replace("\\", "/")
    if norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
        raise ValueError(f"Absolute path rejected in archive: {name!r}")
    if norm in (".", "./"):
        return []
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"Unsafe path traversal rejected in archive: {name!r}")
    return parts


def _inside_root(root: str, candidate: str) -> bool:
    return candidate == root or candidate.startswith(root + os.sep)


def _archive_kind(path: str) -> str:
    low = str(path or "").lower()
    if low.endswith(".zip"):
        return "zip"
    if low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
        return "tar"
    if low.endswith(".tar.zst"):
        return "tar_zst"
    if low.endswith(".7z"):
        return "7z"
    if low.endswith(".rar"):
        return "rar"
    return ""


def _validate_7z_listing(archive_path: str, password: str = "") -> int:
    sevenz = shutil.which("7z")
    if not sevenz:
        raise RuntimeError("7z is required to extract this archive.")
    cmd = [sevenz, "l", "-slt", "-ba"]
    if password:
        cmd.append(f"-p{password}")
    cmd.extend(["--", archive_path])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        if "wrong password" in err.lower():
            raise ValueError("Wrong archive password.")
        raise ValueError(err or "Could not inspect archive with 7z.")

    entries = 0
    total_size = 0
    cur_path = ""
    cur_size = 0
    cur_attr = ""
    cur_symlink = False

    def _flush() -> None:
        nonlocal entries, total_size
        if not cur_path:
            return
        entries += 1
        if entries > MAX_ENTRIES:
            raise ValueError("Archive has too many files.")
        _clean_rel_parts(cur_path)
        if cur_symlink or cur_attr.startswith("l"):
            raise ValueError(f"Symlink entry rejected in archive: {cur_path!r}")
        total_size += cur_size
        if total_size > MAX_BYTES:
            raise ValueError("Archive expands beyond safety limit (30 GiB).")

    for line in proc.stdout.splitlines():
        if not line.strip():
            _flush()
            cur_path = ""
            cur_size = 0
            cur_attr = ""
            cur_symlink = False
            continue
        if line.startswith("Path = "):
            cur_path = line[7:]
        elif line.startswith("Size = "):
            val = line[7:].strip()
            cur_size = int(val) if val.isdigit() else 0
        elif line.startswith("Attributes = "):
            cur_attr = line[13:].strip()
        elif line.startswith("Symbolic Link = ") and line[16:].strip():
            cur_symlink = True
    _flush()
    return total_size


def _extract_with_7z(archive_path: str, dest_dir: str, password: str = "", progress_cb=None, cancel_event: threading.Event | None = None) -> None:
    _validate_7z_listing(archive_path, password=password)
    sevenz = shutil.which("7z")
    os.makedirs(dest_dir, exist_ok=True)
    cmd = [sevenz, "x", "-y", "-bsp1", f"-o{dest_dir}"]
    if password:
        cmd.append(f"-p{password}")
    else:
        cmd.append("-p")
    cmd.extend(["--", archive_path])
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    assert proc.stdout is not None
    tail_lines: list[str] = []
    last_pct = -1
    try:
        for line in proc.stdout:
            if cancel_event and cancel_event.is_set():
                proc.terminate()
                raise InterruptedError("Extraction canceled.")
            m = _SEVENZ_PCT_RE.search(line)
            if m and progress_cb:
                pct = min(100, int(m.group(1)))
                if pct != last_pct:
                    last_pct = pct
                    progress_cb({"phase": "extracting", "percent": pct / 100.0})
            if line.strip():
                tail_lines.append(line.strip())
                if len(tail_lines) > 10:
                    tail_lines.pop(0)
        rc = proc.wait()
        if rc != 0:
            msg = " ".join(tail_lines)
            if "wrong password" in msg.lower():
                raise ValueError("Wrong archive password.")
            raise ValueError(msg or f"7z failed with exit code {rc}.")
    finally:
        if proc.poll() is None:
            proc.kill()
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass


def _extract_with_bsdtar(archive_path: str, dest_dir: str) -> None:
    bsdtar = shutil.which("bsdtar")
    if not bsdtar:
        raise RuntimeError("Neither 7z nor bsdtar is available to extract this archive.")
    list_proc = subprocess.run([bsdtar, "-tvf", archive_path], capture_output=True, text=True, timeout=60)
    if list_proc.returncode != 0:
        raise ValueError((list_proc.stderr or list_proc.stdout).strip() or "Could not inspect archive with bsdtar.")
    entries = 0
    total_size = 0
    for line in list_proc.stdout.splitlines():
        if not line.strip():
            continue
        entries += 1
        if entries > MAX_ENTRIES:
            raise ValueError("Archive has too many files.")
        mode = line[:1]
        if mode in ("l", "h", "c", "b", "p", "s"):
            raise ValueError("Links or special files rejected in archive.")
        parts = line.split(None, 8)
        if len(parts) >= 9:
            sz_tok = parts[4]
            if sz_tok.isdigit():
                total_size += int(sz_tok)
                if total_size > MAX_BYTES:
                    raise ValueError("Archive expands beyond safety limit (30 GiB).")
            _clean_rel_parts(parts[8])
    os.makedirs(dest_dir, exist_ok=True)
    ext = subprocess.run([bsdtar, "-xf", archive_path, "-C", dest_dir], capture_output=True, text=True)
    if ext.returncode != 0:
        raise ValueError((ext.stderr or ext.stdout).strip() or "bsdtar extraction failed.")


def extract_archive_safe(
    archive_path: str,
    dest_dir: str,
    *,
    password: str = "",
    progress_cb=None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """Safely extract a zip, tar*, 7z, or rar archive into *dest_dir*."""
    if not archive_path or not os.path.isfile(archive_path):
        return {"ok": False, "error": f"Archive not found: {archive_path}"}
    kind = _archive_kind(archive_path)
    if not kind:
        return {"ok": False, "error": f"Unsupported archive format: {os.path.basename(archive_path)}"}

    os.makedirs(dest_dir, exist_ok=True)
    root = os.path.realpath(dest_dir)
    if progress_cb:
        progress_cb({"phase": "extracting", "percent": 0.0})

    try:
        if kind == "zip":
            try:
                with zipfile.ZipFile(archive_path) as zf:
                    infos = zf.infolist()
                    if len(infos) > MAX_ENTRIES:
                        raise ValueError("Archive has too many files.")
                    total_bytes = sum(i.file_size for i in infos)
                    if total_bytes > MAX_BYTES:
                        raise ValueError("Archive expands beyond safety limit (30 GiB).")
                    pending = []
                    for info in infos:
                        parts = _clean_rel_parts(info.filename)
                        if info.is_dir():
                            continue
                        if not parts:
                            raise ValueError(f"Unsafe path in archive: {info.filename!r}")
                        mode = info.external_attr >> 16
                        if stat.S_ISLNK(mode):
                            raise ValueError(f"Symlink entry rejected in archive: {info.filename!r}")
                        pending.append((info, parts))

                    pwd = password.encode("utf-8") if password else None
                    written = 0
                    last_pct = -1
                    for info, parts in pending:
                        if cancel_event and cancel_event.is_set():
                            raise InterruptedError("Extraction canceled.")
                        target = os.path.realpath(os.path.join(root, *parts))
                        if not _inside_root(root, target):
                            raise ValueError(f"Archive entry escapes destination: {info.filename!r}")
                        os.makedirs(os.path.dirname(target), exist_ok=True)
                        with zf.open(info, pwd=pwd) as src, open(target, "wb") as dst:
                            while True:
                                chunk = src.read(1024 * 1024)
                                if not chunk:
                                    break
                                dst.write(chunk)
                                written += len(chunk)
                        if total_bytes > 0 and progress_cb:
                            pct = min(100, int(written * 100 / total_bytes))
                            if pct != last_pct:
                                last_pct = pct
                                progress_cb({"phase": "extracting", "percent": pct / 100.0})
                        mode = info.external_attr >> 16
                        if mode & 0o111:
                            try:
                                os.chmod(target, (mode & 0o777) | 0o644)
                            except OSError:
                                pass
            except NotImplementedError:
                # AES-encrypted ZIP -> delegate to 7z with strict pre-listing validation.
                shutil.rmtree(dest_dir, ignore_errors=True)
                _extract_with_7z(archive_path, dest_dir, password=password, progress_cb=progress_cb, cancel_event=cancel_event)

        elif kind == "tar":
            with tarfile.open(archive_path) as tf:
                count = 0
                total_bytes = 0
                for m in tf:
                    if cancel_event and cancel_event.is_set():
                        raise InterruptedError("Extraction canceled.")
                    count += 1
                    if count > MAX_ENTRIES:
                        raise ValueError("Archive has too many files.")
                    parts = _clean_rel_parts(m.name)
                    if m.isdev() or m.isfifo() or m.issym() or m.islnk():
                        raise ValueError(f"Links or special files rejected in archive: {m.name!r}")
                    if not parts:
                        if not m.isdir():
                            raise ValueError(f"Unsafe path in archive: {m.name!r}")
                        continue
                    target = os.path.realpath(os.path.join(root, *parts))
                    if not _inside_root(root, target):
                        raise ValueError(f"Archive entry escapes destination: {m.name!r}")
                    if m.isdir():
                        os.makedirs(target, exist_ok=True)
                        continue
                    if not m.isfile():
                        raise ValueError(f"Unsupported archive entry: {m.name!r}")
                    total_bytes += m.size
                    if total_bytes > MAX_BYTES:
                        raise ValueError("Archive expands beyond safety limit (30 GiB).")
                    os.makedirs(os.path.dirname(target), exist_ok=True)
                    src_f = tf.extractfile(m)
                    if src_f is None:
                        continue
                    with src_f, open(target, "wb") as dst:
                        while True:
                            chunk = src_f.read(1024 * 1024)
                            if not chunk:
                                break
                            dst.write(chunk)
                    if m.mode:
                        try:
                            os.chmod(target, m.mode & 0o777)
                        except OSError:
                            pass

        elif kind == "tar_zst":
            _extract_with_bsdtar(archive_path, dest_dir)

        elif kind in ("7z", "rar"):
            if shutil.which("7z"):
                _extract_with_7z(archive_path, dest_dir, password=password, progress_cb=progress_cb, cancel_event=cancel_event)
            else:
                _extract_with_bsdtar(archive_path, dest_dir)

        if progress_cb:
            progress_cb({"phase": "extracting", "percent": 1.0})
        return {"ok": True, "dest": dest_dir}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def _strip_archive_ext(name: str) -> str:
    low = name.lower()
    for ext in (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst", ".tgz", ".tbz2", ".txz", ".zip", ".7z", ".rar", ".tar"):
        if low.endswith(ext):
            return name[: len(name) - len(ext)]
    return os.path.splitext(name)[0]


_PROTECTED_CHILD_DIRS = frozenset({
    "www", "game", "data", "js", "renpy", "resources", "lib", "bin",
    "monobleedingedge", "d3d12", "movies", "audio", "img", "fonts",
})


def unwrap_extracted_root(stage_dir: str, fallback_name: str) -> tuple[str, str]:
    """Unwrap up to 2 redundant single-child wrapper folders inside *stage_dir*.

    Never unwraps past an already-detected game root or into an engine data
    folder (such as RPG Maker's `www/` or Ren'Py's `game/`).
    """
    cur = stage_dir
    chosen_name = ""
    for _ in range(2):
        # Stop immediately if cur is already a recognizable game root.
        if cur != stage_dir and detect.detect_engine(cur)[0] != "unknown":
            break
        try:
            entries = [
                e for e in os.listdir(cur)
                if e.lower() not in _IGNORED_ROOT_NAMES
            ]
        except OSError:
            break
        if len(entries) != 1:
            break
        child_name = entries[0]
        child_low = child_name.lower()
        if child_low in _PROTECTED_CHILD_DIRS or child_low.endswith("_data"):
            break
        only = os.path.join(cur, child_name)
        if not os.path.isdir(only):
            break
        cur = only
        chosen_name = child_name
    if not chosen_name:
        chosen_name = downloader.sanitize_filename(fallback_name, fallback="game")
    return cur, chosen_name


def _pick_launch_target_in_dir(folder: str, preferred_runner: str = "") -> tuple[str, str]:
    summary = detect.detect_summary(folder)
    det_runner = str(summary.get("runner") or "")
    det_target = str(summary.get("target") or "")
    if preferred_runner == "rpgmaker" and summary.get("supports_rpgmaker_tools"):
        return folder, "rpgmaker"
    if det_runner in ("proton", "rpgmaker", "native") and det_target:
        return det_target, det_runner
    # Fallback: look for any runnable file inside candidates.
    cands = summary.get("candidates") or []
    for c in cands:
        if isinstance(c, dict) and c.get("path") and c.get("runner") in ("proton", "rpgmaker", "native"):
            if preferred_runner and c.get("runner") == preferred_runner:
                return str(c["path"]), preferred_runner
    for c in cands:
        if isinstance(c, dict) and c.get("path") and c.get("runner") in ("proton", "rpgmaker", "native"):
            return str(c["path"]), str(c["runner"])
    if preferred_runner == "rpgmaker":
        return folder, "rpgmaker"
    return folder, (preferred_runner if preferred_runner in ("proton", "rpgmaker", "native") else "proton")


def _default_install_dir(old_folder: str, cfg: dict) -> str:
    cfg_dir = str(cfg.get("install_dir") or "").strip()
    if cfg_dir and os.path.isdir(cfg_dir):
        return cfg_dir
    if old_folder:
        parent = os.path.dirname(os.path.normpath(old_folder))
        if parent and os.path.isdir(parent) and parent != "/":
            return parent
    return os.path.expanduser("~/Games")


def update_preview(gid: str) -> dict:
    from . import store as _store
    games = _store.load_games()
    if gid not in games or not isinstance(games[gid], dict):
        return {"ok": False, "error": f"Game not found: {gid}"}
    game = games[gid]
    runner = str(game.get("runner") or "proton")
    path = str(game.get("path") or "")
    old_folder = detect.game_folder_for(runner, path) if path else ""
    cfg = _store.load_config()
    inst_dir = _default_install_dir(old_folder, cfg)
    saves = (
        upgrade.detect_folder_saves(old_folder, runner, "", runner)
        if old_folder and os.path.isdir(old_folder)
        else {"total_files": 0, "total_bytes": 0, "locations": [], "summary": ""}
    )
    cat = game.get("catalog") if isinstance(game.get("catalog"), dict) else {}
    f95_tid = ""
    f95_url = ""
    for s in (cat.get("sources") or []):
        if isinstance(s, dict) and s.get("provider") == "f95zone":
            f95_tid = str(s.get("id") or "").strip()
            f95_url = str(s.get("url") or (f"https://f95zone.to/threads/{f95_tid}/" if f95_tid else "")).strip()
            break
    return {
        "ok": True,
        "gid": gid,
        "name": str(game.get("name") or gid),
        "installed_version": str(cat.get("installed_version") or ""),
        "latest_version": str(cat.get("latest_version") or ""),
        "old_folder": old_folder,
        "old_folder_exists": bool(old_folder and os.path.isdir(old_folder)),
        "default_install_dir": inst_dir,
        "download_backend": str(cfg.get("download_backend") or "auto"),
        "saves": saves,
        "f95_tid": f95_tid,
        "f95_url": f95_url,
        "cascade_available": downloader.cascade_available(),
    }


def _disambiguate_dest(install_dir: str, folder_name: str, version: str = "") -> str:
    cand = os.path.join(install_dir, folder_name)
    if not os.path.exists(cand):
        return cand
    if version:
        clean_v = re.sub(r"[^A-Za-z0-9._-]+", "_", version).strip("_")
        if clean_v:
            vcand = os.path.join(install_dir, f"{folder_name}_{clean_v}")
            if not os.path.exists(vcand):
                return vcand
    n = 2
    while os.path.exists(os.path.join(install_dir, f"{folder_name}_{n}")):
        n += 1
    return os.path.join(install_dir, f"{folder_name}_{n}")


def install_game_update(
    gid: str,
    install_dir: str = "",
    *,
    url: str = "",
    archive_path: str = "",
    new_version: str = "",
    password: str = "",
    migrate_saves: bool = True,
    remove_old: bool = True,
    delete_archive: bool = False,
    download_backend: str = "auto",
    progress_cb=None,
    cancel_event: threading.Event | None = None,
) -> dict:
    """Download/extract an archive into *install_dir*, migrate saves, and swap the library entry."""
    def _emit(payload: dict) -> None:
        if progress_cb:
            progress_cb(payload)

    games = store.load_games()
    if gid not in games or not isinstance(games[gid], dict):
        return {"ok": False, "error": f"Game not found in library: {gid}"}
    game = games[gid]
    old_runner = str(game.get("runner") or "proton")
    old_path = str(game.get("path") or "")
    old_folder = detect.game_folder_for(old_runner, old_path) if old_path else ""
    cat = game.get("catalog") if isinstance(game.get("catalog"), dict) else {}
    old_ver = str(cat.get("installed_version") or "").strip()

    if old_folder and os.path.isdir(old_folder):
        try:
            strays = process.find_strays(process.stray_token(game))
            if strays:
                return {"ok": False, "error": "Close the running game before updating."}
        except Exception:
            pass

    cfg = store.load_config()
    eff_install_dir = os.path.normpath(os.path.abspath(os.path.expanduser(
        install_dir.strip() or _default_install_dir(old_folder, cfg)
    )))
    try:
        os.makedirs(eff_install_dir, exist_ok=True)
    except OSError as exc:
        return {"ok": False, "error": f"Cannot create install folder: {exc}"}

    token = uuid.uuid4().hex[:8]
    dl_temp_dir = os.path.join(eff_install_dir, f".migaki-dl-{gid}-{token}")
    stage_dir = os.path.join(eff_install_dir, f".migaki-stage-{gid}-{token}")
    downloaded_archive = False
    eff_archive = ""

    try:
        # Step 1: Acquire archive
        if archive_path:
            eff_archive = os.path.abspath(os.path.expanduser(archive_path.strip()))
            if not os.path.isfile(eff_archive):
                return {"ok": False, "error": f"Archive not found: {eff_archive}"}
            if not _archive_kind(eff_archive):
                return {"ok": False, "error": f"Unsupported archive format: {os.path.basename(eff_archive)}"}
        elif url:
            _emit({"phase": "resolving", "message": "Resolving download link…"})
            if download_backend == "cascade" and downloader.cascade_available():
                res = downloader.queue_via_cascade(url, dl_temp_dir, progress_cb=progress_cb, cancel_event=cancel_event)
            else:
                resolved = downloader.resolve_download_url(url)
                if not resolved.get("ok"):
                    return resolved
                res = downloader.download_file(
                    resolved["direct_url"],
                    dl_temp_dir,
                    filename=resolved.get("filename", ""),
                    headers=resolved.get("headers") or {},
                    size_hint=int(resolved.get("size") or 0),
                    progress_cb=progress_cb,
                    cancel_event=cancel_event,
                )
            if not res.get("ok"):
                return res
            eff_archive = str(res["path"])
            downloaded_archive = True
        else:
            return {"ok": False, "error": "Provide a download URL or a local archive file."}

        # Step 2: Safely extract into same-filesystem staging dir
        _emit({"phase": "extracting", "percent": 0.0, "message": "Extracting archive…"})
        ext_res = extract_archive_safe(
            eff_archive,
            stage_dir,
            password=password,
            progress_cb=progress_cb,
            cancel_event=cancel_event,
        )
        if not ext_res.get("ok"):
            return ext_res

        fallback_folder = _strip_archive_ext(os.path.basename(eff_archive))
        extracted_root, folder_name = unwrap_extracted_root(stage_dir, fallback_folder)
        if not os.path.isdir(extracted_root):
            return {"ok": False, "error": "Archive contained no game files."}

        # Step 3: Detect launch target & version
        det_target, det_runner = _pick_launch_target_in_dir(extracted_root, preferred_runner=old_runner)
        rel_target = os.path.relpath(det_target, extracted_root)
        eff_version = str(new_version or "").strip()
        if not eff_version:
            meta = catalog_local.detect_local_metadata(det_target, det_runner, folder_name)
            eff_version = str(meta.get("detected_version") or "").strip()

        # Step 4: Migrate saves & atomic swap
        old_real = os.path.realpath(old_folder) if (old_folder and os.path.isdir(old_folder)) else ""
        candidate_dest = os.path.join(eff_install_dir, folder_name)
        same_folder = bool(old_real) and os.path.realpath(candidate_dest) == old_real

        saves_copied = 0
        saves_backup_dir = ""
        old_folder_removed = False
        old_folder_warning = ""

        if same_folder:
            if migrate_saves:
                _emit({"phase": "migrating_saves", "message": "Migrating saves…"})
                try:
                    from . import saves
                    snap_res = saves.create_snapshot(gid, game, label="pre-update", kind="pre-update")
                    if not snap_res.get("ok") and not snap_res.get("skipped"):
                        old_folder_warning = str(snap_res.get("error") or "Pre-update snapshot failed.")
                except Exception as exc:
                    old_folder_warning = f"Pre-update snapshot failed: {exc}"
                mres = upgrade.migrate_saves(
                    old_folder,
                    extracted_root,
                    old_runner=old_runner,
                    new_runner=det_runner,
                    gid=gid,
                )
                if not mres.get("ok"):
                    return {"ok": False, "error": mres.get("error") or "Save migration failed."}
                saves_copied = int(mres.get("copied") or 0)
                saves_backup_dir = str(mres.get("backup_dir") or "")

            temp_old = f"{old_folder}.migaki-old-{token}"
            os.rename(old_folder, temp_old)
            try:
                os.rename(extracted_root, candidate_dest)
            except OSError as exc:
                # Roll back old folder immediately.
                try:
                    os.rename(temp_old, old_folder)
                except OSError:
                    pass
                return {"ok": False, "error": f"Failed to place updated folder: {exc}"}

            final_target = candidate_dest if rel_target in (".", "") else os.path.join(candidate_dest, rel_target)
            _emit({"phase": "updating_library", "message": "Updating library…"})
            up_res = upgrade.apply_upgrade(
                gid,
                final_target,
                new_runner=det_runner,
                new_version=eff_version,
                migrate_saves_flag=False,
                remove_old_folder_flag=False,
            )
            if not up_res.get("ok"):
                # Roll back the same-folder swap so the original folder is never
                # left stranded as .migaki-old-*.
                rollback_staging = f"{old_folder}.migaki-rollback-{token}"
                try:
                    os.rename(candidate_dest, rollback_staging)
                    os.rename(temp_old, old_folder)
                except OSError:
                    pass
                else:
                    shutil.rmtree(rollback_staging, ignore_errors=True)
                return up_res

            if remove_old:
                tres = upgrade.trash_old_folder(
                    temp_old,
                    new_folder=candidate_dest,
                    games=store.load_games(),
                    skip_gids={gid},
                )
                if tres.get("ok"):
                    old_folder_removed = True
                else:
                    trash_err = str(tres.get("error") or "Could not move old folder to Trash.")
                    old_folder_warning = " | ".join(w for w in (old_folder_warning, trash_err) if w)
            else:
                suffix = re.sub(r"[^A-Za-z0-9._-]+", "_", old_ver or "old").strip("_") or "old"
                keep_path = _disambiguate_dest(eff_install_dir, f"{folder_name}_old_{suffix}")
                try:
                    os.rename(temp_old, keep_path)
                except OSError:
                    pass
            final_dir = candidate_dest
        else:
            final_dir = _disambiguate_dest(eff_install_dir, folder_name, version=eff_version)
            os.rename(extracted_root, final_dir)
            final_target = final_dir if rel_target in (".", "") else os.path.join(final_dir, rel_target)
            _emit({"phase": "updating_library", "message": "Updating library…"})
            up_res = upgrade.apply_upgrade(
                gid,
                final_target,
                new_runner=det_runner,
                new_version=eff_version,
                migrate_saves_flag=migrate_saves,
                remove_old_folder_flag=remove_old,
            )
            if not up_res.get("ok"):
                # Roll back the same-folder swap so the original folder is never
                # left stranded as .migaki-old-*.
                rollback_staging = f"{old_folder}.migaki-rollback-{token}"
                try:
                    os.rename(candidate_dest, rollback_staging)
                    os.rename(temp_old, old_folder)
                except OSError:
                    pass
                else:
                    shutil.rmtree(rollback_staging, ignore_errors=True)
                return up_res
            saves_copied = int(up_res.get("saves_copied") or 0)
            saves_backup_dir = str(up_res.get("saves_backup_dir") or "")
            old_folder_removed = bool(up_res.get("old_folder_removed"))
            old_folder_warning = str(up_res.get("old_folder_warning") or "")

        if delete_archive and eff_archive and os.path.isfile(eff_archive):
            try:
                os.unlink(eff_archive)
            except OSError:
                pass

        result = {
            "ok": True,
            "phase": "done",
            "gid": gid,
            "folder": final_dir,
            "path": final_target,
            "runner": det_runner,
            "installed_version": eff_version,
            "saves_copied": saves_copied,
            "saves_backup_dir": saves_backup_dir,
            "old_folder_removed": old_folder_removed,
            "old_folder_warning": old_folder_warning,
        }
        _emit(result)
        return result
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)
        if downloaded_archive or os.path.isdir(dl_temp_dir):
            shutil.rmtree(dl_temp_dir, ignore_errors=True)
