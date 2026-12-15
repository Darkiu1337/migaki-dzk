#!/usr/bin/env python3
"""Render launch.vbs from the template using argv (never shell-interpolated)."""
from __future__ import annotations

import argparse
import os
import re
import sys


def render(template: str, style: str, game_base: str, game_dir: str,
           game_exe: str, arch: str = "x86") -> bytes:
    if str(style) not in ("0", "1"):
        raise ValueError("hooker style must be 0 or 1")
    if arch not in ("x86", "x64"):
        raise ValueError("arch must be x86 or x64")
    for label, value in (("base", game_base), ("dir", game_dir), ("exe", game_exe)):
        if any(ord(c) < 32 or ord(c) == 127 or c == '"' for c in value):
            raise ValueError(f"unsafe character in {label} path")
    with open(template, "rb") as f:
        t = f.read().decode("utf-8")
    arch_dir = "C:\\Textractor\\" + arch
    # The hooker arch directory is embedded in game_exe-independent args.
    t = t.replace("@HOOKER_DIR@", arch_dir)
    t = t.replace("@HOOKER_EXE@", arch_dir + r"\Textractor.exe")
    t = t.replace("@HOOKER_STYLE@", str(style))
    t = t.replace("@GAME_BASE@", game_base)
    t = t.replace("@GAME_DIR@", game_dir)
    t = t.replace("@GAME_EXE@", game_exe)

    def esc(m):
        return '" & ' + ' & '.join("ChrW(&h%04X)" % ord(c) for c in m.group(0)) + ' & "'

    t = re.sub(r"[^\x00-\x7f]+", esc, t)
    t = t.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
    data = t.encode("ascii")
    return data


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("template")
    ap.add_argument("dest")
    ap.add_argument("--style", required=True)
    ap.add_argument("--base", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--exe", required=True)
    ap.add_argument("--arch", default="x86")
    ap.add_argument("--gameid", default="")
    args = ap.parse_args(argv)
    try:
        data = render(args.template, args.style, args.base, args.dir, args.exe, args.arch)
        os.makedirs(os.path.dirname(os.path.abspath(args.dest)), exist_ok=True)
        fd, tmp = __import__("tempfile").mkstemp(
            prefix=os.path.basename(args.dest) + ".", suffix=".tmp",
            dir=os.path.dirname(os.path.abspath(args.dest)))
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, args.dest)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    except (OSError, ValueError) as exc:
        print(f"render_vbs: {exc}", file=sys.stderr)
        return 1
    print(f"rendered {os.path.basename(args.dest)} (hooker style {args.style})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
