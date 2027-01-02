"""Zero-dependency filesystem, hashing, archive-safety, and Trash utilities.

Shared by `core/updater.py`, `core/saves.py`, `core/portable.py`, `core/upgrade.py`,
`core/prefix.py`, `core/icons.py`, `core/providers/covers.py`, and `core/tools_*.py`
to keep safety invariants in one place without introducing circular imports.
"""
from __future__ import annotations

import datetime
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.parse

ARCHIVE_EXTENSIONS = (
    ".zip", ".7z", ".rar", ".tar", ".tar.gz", ".tgz",
    ".tar.bz2", ".tbz2", ".tar.xz", ".txz", ".tar.zst",
)

SYSTEM_FORBIDDEN_DIRS = frozenset({
    "/", "/home", "/tmp", "/usr", "/var", "/opt", "/mnt", "/media", "/etc", "/root", "/boot", "/proc", "/sys",
})


def real_path(path: str | Path) -> str:
    return os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(str(path)))))


def is_within(child: str | Path, root: str | Path) -> bool:
    rc = real_path(child)
    rr = real_path(root)
    return rc == rr or rc.startswith(rr + os.sep)


def is_same_or_nested(a: str | Path, b: str | Path) -> bool:
    ra = real_path(a)
    rb = real_path(b)
    return ra == rb or ra.startswith(rb + os.sep) or rb.startswith(ra + os.sep)


def clean_rel_parts(name: str, *, allow_root: bool = False) -> list[str]:
    norm = str(name or "").replace("\\", "/")
    if norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
        raise ValueError(f"Absolute path rejected in archive: {name!r}")
    if allow_root and norm in (".", "./"):
        return []
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"Unsafe path traversal rejected in archive: {name!r}")
    return parts


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_bytes(path: str | Path, data: bytes) -> None:
    """Write *data* atomically using a temp file in the target directory."""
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


def collect_dir_files(
    base_dir: str | Path,
    *,
    limit_bytes: int = 512 * 1024 * 1024,
    max_files: int = 20_000,
    follow_symlinks: bool = False,
) -> tuple[list[str], int]:
    """Collect relative file paths inside *base_dir* up to byte/file caps.

    Returns `([], -1)` when either cap is exceeded.
    """
    base = str(base_dir or "")
    if not base or not os.path.isdir(base) or os.path.islink(base):
        return [], 0
    files: list[str] = []
    total = 0
    for root, dirs, fnames in os.walk(base, followlinks=follow_symlinks):
        dirs[:] = sorted(d for d in dirs if not os.path.islink(os.path.join(root, d)))
        for fn in sorted(fnames):
            full = os.path.join(root, fn)
            if os.path.islink(full) or not os.path.isfile(full):
                continue
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            if total + sz > limit_bytes or len(files) >= max_files:
                return [], -1
            files.append(os.path.relpath(full, base))
            total += sz
    return files, total


def sniff_raster_ext(data: bytes) -> str:
    """Detect PNG/JPEG/WEBP magic bytes and return extension (or '')."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return ""


def _freedesktop_trash_move(real_old: str) -> tuple[bool, str]:
    xdg_data = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    trash_dir = os.path.join(xdg_data, "Trash")
    files_dir = os.path.join(trash_dir, "files")
    info_dir = os.path.join(trash_dir, "info")
    try:
        os.makedirs(files_dir, exist_ok=True)
        os.makedirs(info_dir, exist_ok=True)
    except OSError as exc:
        return False, f"Could not create Trash directory: {exc}"

    base = os.path.basename(real_old.rstrip(os.sep)) or "game"
    dest_name = base
    n = 2
    while os.path.exists(os.path.join(files_dir, dest_name)) or os.path.exists(
        os.path.join(info_dir, f"{dest_name}.trashinfo")
    ):
        dest_name = f"{base}.{n}"
        n += 1

    dest_path = os.path.join(files_dir, dest_name)
    info_path = os.path.join(info_dir, f"{dest_name}.trashinfo")
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    enc_path = urllib.parse.quote(real_old, safe="/")
    info_text = f"[Trash Info]\nPath={enc_path}\nDeletionDate={now}\n"

    try:
        fd, tmp_info = tempfile.mkstemp(dir=info_dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(info_text)
            os.replace(tmp_info, info_path)
        except BaseException:
            if os.path.exists(tmp_info):
                os.unlink(tmp_info)
            raise
        shutil.move(real_old, dest_path)
        return True, ""
    except (OSError, shutil.Error) as exc:
        if os.path.exists(info_path):
            try:
                os.unlink(info_path)
            except OSError:
                pass
        return False, f"Could not move folder to Trash: {exc}"


def safe_trash_dir(
    target_dir: str,
    *,
    protected_dirs: list[str] | set[str] | None = None,
    permanent: bool = False,
) -> dict:
    """Safely move *target_dir* to Trash (or permanently delete), refusing system/protected/mount paths."""
    raw = str(target_dir or "").strip()
    if not raw:
        return {"ok": False, "error": "Old folder path is empty."}
    if os.path.islink(raw):
        return {"ok": False, "error": "Refusing to remove a symlinked folder."}
    if not os.path.isdir(raw):
        return {"ok": False, "error": f"Old folder does not exist: {raw}"}

    real_old = real_path(raw)
    home = real_path(os.path.expanduser("~"))
    protected = {real_path(p) for p in (protected_dirs or ()) if p}
    if home:
        protected.add(home)

    if real_old in SYSTEM_FORBIDDEN_DIRS or real_old in protected:
        return {"ok": False, "error": f"Refusing to remove protected folder: {real_old}"}
    if len(Path(real_old).parts) < 3:
        return {"ok": False, "error": f"Refusing to remove shallow folder: {real_old}"}
    if os.path.ismount(real_old):
        return {"ok": False, "error": f"Refusing to remove mount point: {real_old}"}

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

    # Best-effort cleanup of empty single-child wrapper dir.
    parent = os.path.dirname(real_old)
    if (
        parent
        and parent not in SYSTEM_FORBIDDEN_DIRS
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
    return {"ok": True, "method": method, "removed_path": real_old}
