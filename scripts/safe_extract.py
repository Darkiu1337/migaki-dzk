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


def _target(dest: str, parts: list[str]) -> str:
    root = os.path.realpath(dest)
    path = os.path.realpath(os.path.join(root, *parts))
    if path != root and not path.startswith(root + os.sep):
        raise ValueError(f"archive member escapes destination: {'/'.join(parts)!r}")
    return path


def _link_ok(dest: str, member_parts: list[str], target: str) -> None:
    if not target or os.path.isabs(target):
        raise ValueError(f"unsafe link target: {target!r}")
    base = os.path.dirname(os.path.join(dest, *member_parts))
    resolved = os.path.realpath(os.path.join(base, target))
    root = os.path.realpath(dest)
    if resolved != root and not resolved.startswith(root + os.sep):
        raise ValueError(f"link escapes destination: {target!r}")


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
        for info, parts in pending:
            out = _target(dest, parts)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with zf.open(info) as src, open(out, "wb") as dst:
                while True:
                    chunk = src.read(1024 * 1024)
                    if not chunk:
                        break
                    dst.write(chunk)


def extract_tar(path: str, dest: str, max_bytes: int) -> None:
    with tarfile.open(path) as tf:
        members = tf.getmembers()
        if len(members) > MAX_MEMBERS:
            raise ValueError("archive has too many members")
        total = sum(m.size for m in members if m.isfile())
        if total > max_bytes:
            raise ValueError("archive expands beyond size limit")
        for m in members:
            parts = _clean_parts(m.name)
            if m.isdev() or m.isfifo():
                raise ValueError(f"special file rejected: {m.name!r}")
            if not parts:
                if not m.isdir():
                    raise ValueError(f"unsafe archive member path: {m.name!r}")
                continue
            if m.issym():
                _link_ok(dest, parts, m.linkname)
            elif m.islnk():
                link_parts = _clean_parts(m.linkname)
                if not link_parts:
                    raise ValueError(f"unsafe link target: {m.linkname!r}")
                _target(dest, link_parts)
            elif not (m.isdir() or m.isfile()):
                raise ValueError(f"unsupported entry rejected: {m.name!r}")
        os.makedirs(dest, exist_ok=True)
        for m in members:
            parts = _clean_parts(m.name)
            if not parts:
                continue
            out = _target(dest, parts)
            if m.isdir():
                os.makedirs(out, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            if m.issym():
                try:
                    os.unlink(out)
                except OSError:
                    pass
                os.symlink(m.linkname, out)
                continue
            if m.islnk():
                src = _target(dest, _clean_parts(m.linkname))
                if not os.path.isfile(src):
                    raise ValueError(f"hardlink target missing: {m.linkname!r}")
                os.makedirs(os.path.dirname(out), exist_ok=True)
                try:
                    os.unlink(out)
                except OSError:
                    pass
                try:
                    os.link(src, out)
                except OSError:
                    shutil.copyfile(src, out)
                continue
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
