#!/usr/bin/env python3
"""Safely extract a zip or tar archive with bounds and path/symlink checks.

Usage: safe_extract.py zip|tar ARCHIVE DEST [MAX_BYTES]

Rejects absolute paths, '..' traversal, device/FIFO entries, escaping
symlinks/hardlinks and oversized archives. Exits non-zero with a concise
message on any violation, before writing outside DEST.
"""
from __future__ import annotations

import os
import shutil
import stat
import sys
import tarfile
import tempfile
import zipfile

DEFAULT_MAX_BYTES = 5 * 1024 * 1024 * 1024  # 5 GiB
MAX_MEMBERS = 20000


def _clean_parts(name: str) -> list[str]:
    name = name.replace("\\", "/")
    if name.startswith("/") or (len(name) > 1 and name[1] == ":"):
        raise ValueError(f"absolute archive member path: {name!r}")
    if name in (".", "./"):
        return []  # archive root entry (e.g. `tar -C dir -cf out.tar .`)
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError(f"unsafe archive member path: {name!r}")
    return parts


def _inside(root: str, path: str) -> bool:
    return path == root or path.startswith(root + os.sep)


def _target_cached(root: str, parts: list[str], dir_cache: dict[str, str]) -> str:
    parent_key = os.path.join(*parts[:-1]) if len(parts) > 1 else ""
    if parent_key:
        real_parent = dir_cache.get(parent_key)
        if real_parent is None:
            real_parent = os.path.realpath(os.path.join(root, parent_key))
            if not _inside(root, real_parent):
                raise ValueError(f"archive member escapes destination: {'/'.join(parts)!r}")
            dir_cache[parent_key] = real_parent
    else:
        real_parent = root
    candidate = os.path.join(real_parent, parts[-1])
    if os.path.islink(candidate):
        resolved = os.path.realpath(candidate)
        if not _inside(root, resolved):
            raise ValueError(f"archive member escapes destination: {'/'.join(parts)!r}")
        return resolved
    return candidate


def _link_ok_cached(root: str, member_parts: list[str], target: str) -> None:
    if not target or os.path.isabs(target):
        raise ValueError(f"unsafe link target: {target!r}")
    base = os.path.dirname(os.path.join(root, *member_parts))
    resolved = os.path.realpath(os.path.join(base, target))
    if not _inside(root, resolved):
        raise ValueError(f"link escapes destination: {target!r}")


def _ensure_dir_cached(path: str, created_dirs: set[str]) -> None:
    if path and path not in created_dirs:
        os.makedirs(path, exist_ok=True)
        created_dirs.add(path)


def extract_zip(path: str, dest: str, max_bytes: int) -> None:
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            raise ValueError("archive has too many members")
        total = sum(i.file_size for i in infos)
        if total > max_bytes:
            raise ValueError("archive expands beyond size limit")
        pending = []
        for info in infos:
            parts = _clean_parts(info.filename)
            if info.is_dir():
                continue
            if not parts:
                raise ValueError(f"unsafe archive member path: {info.filename!r}")
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError(f"symlink entry rejected: {info.filename!r}")
            pending.append((info, parts))
        os.makedirs(dest, exist_ok=True)
        root = os.path.realpath(dest)
        dir_cache: dict[str, str] = {}
        created_dirs: set[str] = {root}
        for info, parts in pending:
            out = _target_cached(root, parts, dir_cache)
            _ensure_dir_cached(os.path.dirname(out), created_dirs)
            with zf.open(info) as src, open(out, "wb") as dst:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)


def _merge_staging_into_dest(stage_root: str, dest: str) -> None:
    if not os.path.exists(dest):
        os.replace(stage_root, dest)
        return
    for entry in os.scandir(stage_root):
        src = entry.path
        dst = os.path.join(dest, entry.name)
        if entry.is_dir(follow_symlinks=False) and os.path.isdir(dst) and not os.path.islink(dst):
            _merge_staging_into_dest(src, dst)
        else:
            if os.path.isdir(dst) and not os.path.islink(dst):
                shutil.rmtree(dst)
            elif entry.is_dir(follow_symlinks=False) and os.path.lexists(dst):
                os.unlink(dst)
            os.replace(src, dst)


def extract_tar(path: str, dest: str, max_bytes: int) -> None:
    abs_dest = os.path.abspath(dest)
    parent_dir = os.path.dirname(abs_dest) or "."
    os.makedirs(parent_dir, exist_ok=True)
    stage = tempfile.mkdtemp(prefix=".safe-extract-", dir=parent_dir)
    moved_stage = False
    try:
        stage_root = os.path.realpath(stage)
        dir_cache: dict[str, str] = {}
        created_dirs: set[str] = {stage_root}
        count = 0
        total = 0
        with tarfile.open(path) as tf:
            for m in tf:
                count += 1
                if count > MAX_MEMBERS:
                    raise ValueError("archive has too many members")
                parts = _clean_parts(m.name)
                if m.isdev() or m.isfifo():
                    raise ValueError(f"special file rejected: {m.name!r}")
                if not parts:
                    if not m.isdir():
                        raise ValueError(f"unsafe archive member path: {m.name!r}")
                    continue
                if m.isfile():
                    total += m.size
                    if total > max_bytes:
                        raise ValueError("archive expands beyond size limit")
                out = _target_cached(stage_root, parts, dir_cache)
                if m.isdir():
                    _ensure_dir_cached(out, created_dirs)
                    continue
                if m.issym():
                    _link_ok_cached(stage_root, parts, m.linkname)
                    _ensure_dir_cached(os.path.dirname(out), created_dirs)
                    try:
                        os.unlink(out)
                    except OSError:
                        pass
                    os.symlink(m.linkname, out)
                    dir_cache.clear()
                    continue
                if m.islnk():
                    link_parts = _clean_parts(m.linkname)
                    if not link_parts:
                        raise ValueError(f"unsafe link target: {m.linkname!r}")
                    src = _target_cached(stage_root, link_parts, dir_cache)
                    if not os.path.isfile(src):
                        raise ValueError(f"hardlink target missing: {m.linkname!r}")
                    _ensure_dir_cached(os.path.dirname(out), created_dirs)
                    try:
                        os.unlink(out)
                    except OSError:
                        pass
                    try:
                        os.link(src, out)
                    except OSError:
                        shutil.copyfile(src, out)
                    continue
                if not m.isfile():
                    raise ValueError(f"unsupported entry rejected: {m.name!r}")
                _ensure_dir_cached(os.path.dirname(out), created_dirs)
                src_f = tf.extractfile(m)
                if src_f is None:
                    raise ValueError(f"cannot read member: {m.name!r}")
                with src_f, open(out, "wb") as dst:
                    while True:
                        chunk = src_f.read(1024 * 1024)
                        if not chunk:
                            break
                        dst.write(chunk)
                if m.mode:
                    try:
                        os.chmod(out, m.mode & 0o777)
                    except OSError:
                        pass
        if os.path.islink(abs_dest) and not os.path.exists(abs_dest):
            os.unlink(abs_dest)
        if not os.path.exists(abs_dest):
            os.replace(stage_root, abs_dest)
            moved_stage = True
        else:
            _merge_staging_into_dest(stage_root, abs_dest)
    finally:
        if not moved_stage:
            shutil.rmtree(stage, ignore_errors=True)


def main(argv: list[str]) -> int:
    if len(argv) < 3 or argv[0] not in ("zip", "tar"):
        print("usage: safe_extract.py zip|tar ARCHIVE DEST [MAX_BYTES]", file=sys.stderr)
        return 2
    kind, archive, dest = argv[0], argv[1], argv[2]
    max_bytes = int(argv[3]) if len(argv) > 3 else DEFAULT_MAX_BYTES
    existed = os.path.exists(dest)
    try:
        (extract_zip if kind == "zip" else extract_tar)(archive, dest, max_bytes)
    except (OSError, ValueError, zipfile.BadZipFile, tarfile.TarError) as exc:
        if not existed:
            shutil.rmtree(dest, ignore_errors=True)
        print(f"safe_extract: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
