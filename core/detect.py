"""Pure-Python game engine detection, launch target resolution, and runner reconciliation.

Replaces the old bash round-trip (`core/system.py -> bash migaki-lib.sh -> python3`)
with direct filesystem + PE header inspection, giving both the C++ GUI and the
bash TUI/runners a single fast, testable implementation.
"""
from __future__ import annotations

import json
import os
import re
import struct
from pathlib import Path

_HELPER_PREFIXES = (
    "unitycrashhandler",
    "notification_helper",
    "nwjc",
    "payload",
    "vcredist",
    "vc_redist",
    "dxsetup",
    "dotnetfx",
    "crashpad_handler",
    "crash_reporter",
    "crashhandler",
    "bugsplat",
    "senddmp",
    "unins",
    "ue4prereq",
    "ueprereq",
    "directx",
    "zsync",
    "elevate",
    "7z",
    "ffmpeg",
    "ffprobe",
)
_HELPER_SUBSTRINGS = ("uninstall", "setup")

_UTILITY_EXE_TOKENS = (
    "config",
    "setting",
    "manual",
    "readme",
    "editor",
    "tool",
    "updater",
    "benchmark",
    "server",
    "dedicated",
    "register",
    "32bit",
    "-32",
    "_32",
)

_SCAN_IGNORED_DIRS = {
    "__macosx",
    "saves",
    "backups",
    "redist",
    "_commonredist",
    "runtime",
    "node_modules",
}

_GENERIC_INNER_DIRS = {
    "game",
    "bin",
    "win",
    "win64",
    "win32",
    "windows",
    "linux",
    "build",
    "release",
    "data",
    "app",
}


def is_helper_exe(path: str | Path) -> bool:
    low = os.path.basename(str(path)).lower()
    if any(low.startswith(p) for p in _HELPER_PREFIXES):
        return True
    return any(s in low for s in _HELPER_SUBSTRINGS)


def is_windows_pe(path: str | Path) -> bool:
    """True when the file starts with the Windows PE magic ('MZ')."""
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"MZ"
    except OSError:
        return False


def is_linux_elf(path: str | Path) -> bool:
    """True when the file starts with the Linux ELF magic ('\\x7fELF')."""
    try:
        with open(path, "rb") as f:
            return f.read(4) == b"\x7fELF"
    except OSError:
        return False


def game_folder_for(runner: str, path: str | Path) -> str:
    """Return the normalized game root folder for a `(runner, path)` entry.

    Works even after the path or folder has been deleted from disk.
    """
    p = str(path or "").strip()
    if not p:
        return ""
    norm = os.path.normpath(os.path.abspath(os.path.expanduser(p)))
    if runner == "rpgmaker" or os.path.isdir(norm):
        return norm
    return os.path.dirname(norm)


def _is_utility_exe_name(filename: str) -> bool:
    stem = os.path.splitext(filename.lower())[0]
    return any(tok in stem for tok in _UTILITY_EXE_TOKENS)


def _rank_windows_exes(directory: str | Path, exes: list[str]) -> list[str]:
    """Order candidate `.exe` files so the most likely main game executable comes first."""
    folder_stem = os.path.basename(os.path.normpath(str(directory))).lower()

    def _key(p: str) -> tuple[int, int, str]:
        base = os.path.basename(p)
        low = base.lower()
        stem = os.path.splitext(low)[0]
        is_util = _is_utility_exe_name(base)
        if not is_util and folder_stem and stem == folder_stem:
            return (0, 0, low)
        if low in ("game.exe", "rpg_rt.exe"):
            return (1, 0, low)
        if not is_util:
            try:
                size = os.path.getsize(p)
            except OSError:
                size = 0
            return (2, -size, low)
        return (3, 0, low)

    return sorted(exes, key=_key)


def _exe_rank_tier(directory: str | Path, exe_path: str) -> int:
    folder_stem = os.path.basename(os.path.normpath(str(directory))).lower()
    base = os.path.basename(exe_path)
    low = base.lower()
    stem = os.path.splitext(low)[0]
    is_util = _is_utility_exe_name(base)
    if not is_util and folder_stem and stem == folder_stem:
        return 0
    if low in ("game.exe", "rpg_rt.exe"):
        return 1
    if not is_util:
        return 2
    return 3


def pe_arch(path: str | Path) -> str:
    """Return 'x64', 'x86', or '' by reading the PE COFF Machine field."""
    try:
        with open(path, "rb") as f:
            if f.read(2) != b"MZ":
                return ""
            f.seek(0x3C)
            raw_off = f.read(4)
            if len(raw_off) < 4:
                return ""
            e_lfanew = struct.unpack("<I", raw_off)[0]
            f.seek(e_lfanew)
            if f.read(4) != b"PE\0\0":
                return ""
            raw_m = f.read(2)
            if len(raw_m) < 2:
                return ""
            machine = struct.unpack("<H", raw_m)[0]
        if machine == 0x8664:
            return "x64"
        if machine == 0x014C:
            return "x86"
        return ""
    except (OSError, struct.error, ValueError):
        return ""


def list_windows_exes(directory: str | Path) -> list[str]:
    """Return sorted full paths of all non-helper Windows `.exe` files in `directory`."""
    d = str(directory)
    if not os.path.isdir(d):
        return []
    exes: list[str] = []
    try:
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith(".exe"):
                continue
            p = os.path.join(d, fn)
            if os.path.isfile(p) and not is_helper_exe(p):
                exes.append(p)
    except OSError:
        return []
    return exes


_WEBVIEW2_MARKERS = (
    b"ICoreWebView2",
    b"WebView2Loader",
    b"CoreWebView2Environment",
)
_PREFERRED_NESTED_WEB_DIRS = ("files", "app", "game", "web", "content")
_TITLE_TAG_RE = re.compile(r"<title[^>]*>\s*([^<]+?)\s*</title>", re.IGNORECASE | re.DOTALL)


def is_webview2_exe(path: str | Path) -> bool:
    """True for a Windows PE binary that embeds/loads Microsoft WebView2."""
    p = str(path or "")
    if not p or not os.path.isfile(p) or not is_windows_pe(p):
        return False
    try:
        size = os.path.getsize(p)
        if size <= 0 or size > 16 * 1024 * 1024:
            return False
        limit = min(size, 4 * 1024 * 1024)
        chunk_size = 256 * 1024
        read_total = 0
        tail = b""
        with open(p, "rb") as f:
            while read_total < limit:
                to_read = min(chunk_size, limit - read_total)
                chunk = f.read(to_read)
                if not chunk:
                    break
                buf = tail + chunk
                if any(marker in buf for marker in _WEBVIEW2_MARKERS):
                    return True
                tail = chunk[-64:]
                read_total += len(chunk)
    except OSError:
        return False
    return False


def _rpgmaker_core_in_dir(web_dir: str) -> str:
    """Return 'MZ', 'MV', or '' if *web_dir* contains an RPG Maker MV/MZ web root."""
    if not os.path.isfile(os.path.join(web_dir, "index.html")):
        return ""
    if os.path.isfile(os.path.join(web_dir, "js", "rmmz_core.js")):
        return "MZ"
    if os.path.isfile(os.path.join(web_dir, "js", "rpg_core.js")):
        return "MV"
    return ""


def find_rpgmaker_web_root(directory: str | Path) -> tuple[str, str, str] | None:
    """Locate an RPG Maker MV/MZ web root from a file or directory path.

    Returns ``(web_root, core, layout)`` where:
      - ``core`` is ``'MZ'`` or ``'MV'``
      - ``layout`` is ``'www'``, ``'root'``, or ``'nested'``
    or ``None`` when no RPG Maker web root is found.
    """
    t = str(directory or "").strip()
    if not t:
        return None
    if os.path.isfile(t):
        d = os.path.dirname(os.path.abspath(t))
    elif os.path.isdir(t):
        d = os.path.abspath(t)
    else:
        return None

    www_dir = os.path.join(d, "www")
    core = _rpgmaker_core_in_dir(www_dir)
    if core:
        return (www_dir, core, "www")

    core = _rpgmaker_core_in_dir(d)
    if core:
        return (d, core, "root")

    try:
        entries = sorted(os.listdir(d))
    except OSError:
        return None

    subdirs = []
    seen = set()
    by_lower = {fn.lower(): fn for fn in entries}
    for pref in _PREFERRED_NESTED_WEB_DIRS:
        fn = by_lower.get(pref)
        if fn and fn not in seen:
            seen.add(fn)
            subdirs.append(fn)
    for fn in entries:
        low = fn.lower()
        if fn in seen or fn.startswith(".") or low in _SCAN_IGNORED_DIRS or low == "migaki_decrypted":
            continue
        seen.add(fn)
        subdirs.append(fn)

    for fn in subdirs:
        sub = os.path.join(d, fn)
        if not os.path.isdir(sub):
            continue
        core = _rpgmaker_core_in_dir(sub)
        if core:
            return (sub, core, "nested")
    return None


def _has_ward_portable_js(web_root: str) -> bool:
    if not web_root:
        return False
    p = os.path.join(web_root, "js", "portable.js")
    if not os.path.isfile(p):
        return False
    try:
        with open(p, "rb") as f:
            data = f.read(512 * 1024)
        return b"installWardStorage" in data or b"WardPortableFiles" in data
    except OSError:
        return False


def rpgmaker_layout(target: str | Path) -> dict:
    """Resolve full RPG Maker MV/MZ layout metadata for *target*."""
    engine, _runner, _conf, det_root, _detail = detect_engine(target)
    t = str(target or "").strip()
    if det_root and os.path.isdir(det_root):
        root = det_root
    elif t and os.path.isdir(t):
        root = os.path.abspath(t)
    elif t and os.path.isfile(t):
        root = os.path.dirname(os.path.abspath(t))
    else:
        root = det_root

    wr = find_rpgmaker_web_root(root) if root else None
    web_root, core, layout = wr if wr else ("", "", "")
    exes = list_windows_exes(root) if root else []
    has_wv2_exe = any(is_webview2_exe(p) for p in exes)
    has_portable_js = bool(web_root and os.path.isfile(os.path.join(web_root, "js", "portable.js")))
    has_ward_portable = _has_ward_portable_js(web_root)
    is_webview2 = bool(layout == "nested" or has_wv2_exe or has_portable_js)

    if root and (
        has_ward_portable
        or os.path.isdir(os.path.join(root, "Save"))
        or (layout == "nested" and is_webview2)
    ):
        save_dir = os.path.join(root, "Save")
    elif web_root:
        save_dir = os.path.join(web_root, "save")
    else:
        save_dir = ""

    title = ""
    if web_root:
        sys_json = os.path.join(web_root, "data", "System.json")
        if os.path.isfile(sys_json):
            try:
                with open(sys_json, encoding="utf-8-sig", errors="replace") as f:
                    sdata = json.load(f)
                if isinstance(sdata, dict):
                    title = str(sdata.get("gameTitle") or "").strip()
            except (OSError, ValueError):
                pass
        if not title:
            idx_html = os.path.join(web_root, "index.html")
            if os.path.isfile(idx_html):
                try:
                    with open(idx_html, encoding="utf-8-sig", errors="replace") as f:
                        html = f.read(32768)
                    m = _TITLE_TAG_RE.search(html)
                    if m:
                        title = m.group(1).strip()
                except OSError:
                    pass
    if not title and root:
        title = os.path.basename(root.rstrip(os.sep))

    width, height = (1280, 720) if core == "MZ" else (816, 624)
    if root and engine == "rpgmaker-mv":
        try:
            from . import upscale as _upscale
            base_res = _upscale.engine_base(root, "rpgmaker")
            if base_res and "x" in base_res.lower():
                w_str, h_str = base_res.lower().split("x", 1)
                w, h = int(w_str), int(h_str)
                if w > 0 and h > 0:
                    width, height = w, h
        except Exception:
            pass

    icon = ""
    if web_root and os.path.isfile(os.path.join(web_root, "icon", "icon.png")):
        icon = "icon/icon.png"

    return {
        "engine": engine,
        "root": root,
        "web_root": web_root,
        "core": core,
        "layout": layout,
        "is_webview2": is_webview2,
        "has_ward_portable": has_ward_portable,
        "save_dir": save_dir,
        "title": title,
        "width": width,
        "height": height,
        "icon": icon,
    }


def _is_alternate_rpgmaker_exe(path: str | Path) -> bool:
    """True for a non-stock Windows `.exe` inside an RPG Maker folder (e.g. `Game_en.exe`)."""
    p = str(path or "")
    if not p or not os.path.isfile(p):
        return False
    base = os.path.basename(p).lower()
    return (
        base.endswith(".exe")
        and base != "game.exe"
        and not is_helper_exe(p)
        and is_windows_pe(p)
        and not is_webview2_exe(p)
    )


def main_exe(directory: str | Path) -> str:
    """Pick the main Windows executable in `directory`, or '' if ambiguous."""
    d = str(directory)
    if not os.path.isdir(d):
        return ""
    for cand in ("Game.exe", "GAME.EXE"):
        p = os.path.join(d, cand)
        if os.path.isfile(p):
            return p
    base = os.path.basename(d.rstrip("/"))
    for ext in (".exe", ".EXE"):
        p = os.path.join(d, base + ext)
        if os.path.isfile(p):
            return p
    cands = []
    try:
        for fn in sorted(os.listdir(d)):
            if not fn.lower().endswith(".exe"):
                continue
            p = os.path.join(d, fn)
            if os.path.isfile(p) and not is_helper_exe(p):
                cands.append(p)
    except OSError:
        return ""
    return cands[0] if len(cands) == 1 else ""


def renpy_launcher(directory: str | Path) -> str:
    """Return the Linux `.sh` launcher for a Ren'Py distro with a Linux runtime, or ''."""
    d = str(directory)
    if not (os.path.isdir(os.path.join(d, "renpy")) and os.path.isdir(os.path.join(d, "game"))):
        return ""
    sh = ""
    try:
        entries = sorted(os.listdir(d))
    except OSError:
        return ""
    for fn in entries:
        if fn.endswith(".py"):
            stem = fn[:-3]
            cand = os.path.join(d, stem + ".sh")
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                sh = cand
                break
    if not sh:
        for fn in entries:
            if fn.endswith(".sh"):
                cand = os.path.join(d, fn)
                if os.path.isfile(cand) and os.access(cand, os.X_OK):
                    sh = cand
                    break
    if not sh:
        return ""
    stem = os.path.basename(sh)[:-3]
    for plat in ("linux-x86_64", "linux-i686", "linux-aarch64", "linux-armv7l",
                 "py3-linux-x86_64", "py2-linux-x86_64"):
        lib = os.path.join(d, "lib", plat)
        if not os.path.isdir(lib):
            continue
        named = os.path.join(lib, stem)
        if os.path.isfile(named) and os.access(named, os.X_OK):
            return sh
        try:
            for eng in os.listdir(lib):
                ep = os.path.join(lib, eng)
                if os.path.isfile(ep) and os.access(ep, os.X_OK):
                    return sh
        except OSError:
            continue
    return ""


def _has_ext(directory: str, suffixes: tuple[str, ...]) -> bool:
    try:
        for fn in os.listdir(directory):
            low = fn.lower()
            if any(low.endswith(s) for s in suffixes):
                return True
    except OSError:
        pass
    return False


def _find_renpy_root(directory: str) -> str:
    """Resolve the Ren'Py root even if the user picked an exe under lib/<platform>/."""
    if os.path.isdir(os.path.join(directory, "renpy")) and os.path.isdir(os.path.join(directory, "game")):
        return directory
    parent = os.path.dirname(directory.rstrip("/"))
    if os.path.basename(parent).lower() == "lib":
        grand = os.path.dirname(parent)
        if os.path.isdir(os.path.join(grand, "renpy")) and os.path.isdir(os.path.join(grand, "game")):
            return grand
    return ""


def detect_engine(target: str | Path) -> tuple[str, str, str, str, str]:
    """Detect engine from a file or directory path.

    Returns `(engine, runner, confidence, root, detail)`:
      engines: rpgmaker-mv, rpgmaker-xp, renpy-native, renpy-windows, renpy-unknown,
               unity-windows, unity-linux, godot-windows, godot, electron, kirikiri,
               tyrano, appimage, exe, elf, unknown.
      runners: proton, rpgmaker, native, ask.
      confidence: high, medium, low.
    """
    t = str(target or "").strip()
    if not t:
        return ("unknown", "ask", "low", "", "no path given")
    if os.path.isfile(t):
        d = os.path.dirname(os.path.abspath(t))
    elif os.path.isdir(t):
        d = os.path.abspath(t)
    else:
        return ("unknown", "ask", "low", t, "no such path")

    base = os.path.basename(d)

    # 1. RPG Maker MV / MZ (Chromium/NW.js, incl. nested/WebView2 portable layouts)
    wr = find_rpgmaker_web_root(d)
    if wr is not None:
        _web_root, core, layout = wr
        root = d
        if layout == "root":
            parent = os.path.dirname(d)
            if base == "www":
                root = parent
                exes = list_windows_exes(root)
                non_wv2_alts = [
                    os.path.basename(p) for p in exes
                    if os.path.basename(p).lower() != "game.exe" and not is_webview2_exe(p)
                ]
                has_wv2 = any(is_webview2_exe(p) for p in exes)
                if has_wv2:
                    detail = f"RPG Maker {core} (WebView2 portable)"
                    if non_wv2_alts:
                        detail += f" (+ {', '.join(non_wv2_alts)})"
                    return ("rpgmaker-mv", "rpgmaker", "high", root, detail)
                return ("rpgmaker-mv", "rpgmaker", "high", root, f"RPG Maker {core} (www/ depth)")
            parent_exes = list_windows_exes(parent)
            if base.lower() == "files" or any(is_webview2_exe(p) for p in parent_exes):
                root = parent
                layout = "nested"

        exes = list_windows_exes(root)
        has_wv2 = any(is_webview2_exe(p) for p in exes)
        non_wv2_alts = [
            os.path.basename(p) for p in exes
            if os.path.basename(p).lower() != "game.exe" and not is_webview2_exe(p)
        ]
        if _is_alternate_rpgmaker_exe(t):
            return ("rpgmaker-mv", "proton", "high", root, f"RPG Maker {core} ({os.path.basename(t)})")
        if layout == "nested" or has_wv2:
            detail = f"RPG Maker {core} (WebView2 portable)"
            if non_wv2_alts:
                detail += f" (+ {', '.join(non_wv2_alts)})"
            return ("rpgmaker-mv", "rpgmaker", "high", root, detail)
        if layout == "www":
            if non_wv2_alts:
                return ("rpgmaker-mv", "rpgmaker", "high", root, f"RPG Maker {core} (+ {', '.join(non_wv2_alts)})")
            return ("rpgmaker-mv", "rpgmaker", "high", root, f"RPG Maker {core}")
        if non_wv2_alts:
            return ("rpgmaker-mv", "rpgmaker", "high", root, f"RPG Maker {core} (+ {', '.join(non_wv2_alts)})")
        return ("rpgmaker-mv", "rpgmaker", "high", root, f"RPG Maker {core} desktop export")

    # 2. RPG Maker 2000 / 2003 (RPG_RT)
    try:
        entries = sorted(os.listdir(d))
    except OSError:
        entries = []
    entries_lower = {fn.lower() for fn in entries}

    if (
        "rpg_rt.ldb" in entries_lower
        or "rpg_rt.lmt" in entries_lower
        or ("rpg_rt.exe" in entries_lower and "rpg_rt.ini" in entries_lower)
    ):
        return ("rpgmaker-2k", "proton", "high", d, "RPG Maker 2000/2003 — runs under Proton")

    # 3. RPG Maker XP / VX / VX Ace (RGSS)
    data_dir = os.path.join(d, "Data")
    has_rgss_archive = any(fn.lower().endswith((".rgssad", ".rgss2a", ".rgss3a")) for fn in entries)
    if has_rgss_archive or (os.path.isdir(data_dir) and _has_ext(data_dir, (".rxdata", ".rvdata", ".rvdata2"))):
        if has_rgss_archive or os.path.isfile(os.path.join(d, "Game.ini")):
            return ("rpgmaker-xp", "proton", "high", d, "RPG Maker RGSS (XP/VX/VXAce) — runs best under Proton")
        return ("rpgmaker-xp", "proton", "medium", d, "RPG Maker RGSS data without Game.ini")

    # 4. Ren'Py (native Linux or Windows)
    rp_root = _find_renpy_root(d)
    if rp_root:
        if renpy_launcher(rp_root):
            return ("renpy-native", "native", "high", rp_root, "Ren'Py with Linux runtime")
        if main_exe(rp_root) or list_windows_exes(rp_root):
            return ("renpy-windows", "proton", "high", rp_root, "Ren'Py Windows build (ANGLE/DXVK under Proton)")
        return ("renpy-unknown", "ask", "low", rp_root, "Ren'Py layout, no runnable launcher found")

    # 5. Unity (prefer Linux ELF when both platforms exist)
    data_dirs = [fn for fn in entries if fn.endswith("_Data") and os.path.isdir(os.path.join(d, fn))]
    if data_dirs:
        elf = ""
        for fn in entries:
            if fn.lower().endswith((".x86_64", ".x86")):
                p = os.path.join(d, fn)
                if os.path.isfile(p) and os.access(p, os.X_OK):
                    elf = p
                    break
        if not elf:
            prefixes = {dd[:-5] for dd in data_dirs}
            for fn in entries:
                if fn in prefixes:
                    p = os.path.join(d, fn)
                    if os.path.isfile(p) and os.access(p, os.X_OK) and is_linux_elf(p):
                        elf = p
                        break
        if elf:
            return ("unity-linux", "native", "high", d, "Unity Linux bundle")
        if (
            os.path.isfile(os.path.join(d, "GameAssembly.dll"))
            or os.path.isdir(os.path.join(d, "MonoBleedingEdge"))
            or os.path.isfile(os.path.join(d, "UnityPlayer.dll"))
        ):
            if main_exe(d) or list_windows_exes(d):
                return ("unity-windows", "proton", "high", d, "Unity Windows bundle")
        for fn in entries:
            if fn.lower().endswith((".x86_64", ".x86")):
                p = os.path.join(d, fn)
                if os.path.isfile(p):
                    return ("unity-linux", "native", "high", d, "Unity Linux bundle")
        for fn in entries:
            p = os.path.join(d, fn)
            if os.path.isfile(p) and os.access(p, os.X_OK) and "." not in fn:
                return ("unity-linux", "native", "high", d, "Unity Linux bundle")

    # 6. Godot
    if _has_ext(d, (".pck",)):
        for fn in entries:
            low = fn.lower()
            if low.endswith((".exe", ".dll", ".so", ".pck")) or low.startswith("."):
                continue
            p = os.path.join(d, fn)
            if os.path.isfile(p) and os.access(p, os.X_OK) and is_linux_elf(p):
                return ("godot-linux", "native", "high", d, "Godot Linux bundle")
        if main_exe(d) or list_windows_exes(d):
            return ("godot-windows", "proton", "medium", d, "Godot .pck + Windows executable")
        return ("godot", "ask", "low", d, "Godot data without clear launcher")

    # 7. Electron / Chromium app
    res_dir = os.path.join(d, "resources")
    if os.path.isdir(res_dir) and _has_ext(res_dir, (".asar",)):
        return ("electron", "proton", "medium", d, "Electron bundle")

    # 8. KiriKiri visual novels
    if "data.xp3" in entries_lower and (main_exe(d) or list_windows_exes(d)):
        return ("kirikiri", "proton", "high", d, "KiriKiri visual novel (DirectX)")

    # 9. WOLF RPG Editor
    has_wolf = (
        "data.wolf" in entries_lower
        or os.path.isfile(os.path.join(d, "Data", "BasicData", "Game.dat"))
        or os.path.isfile(os.path.join(d, "Data", "BasicData", "SysDatabase.dat"))
    )
    if has_wolf and list_windows_exes(d):
        return ("wolfrpg", "proton", "high", d, "WOLF RPG Editor — runs under Proton")

    # 10. TyranoBuilder / TyranoScript
    if (
        os.path.isdir(os.path.join(d, "tyrano"))
        and os.path.isdir(os.path.join(d, "data"))
        and os.path.isfile(os.path.join(d, "index.html"))
    ):
        return ("tyrano", "rpgmaker", "medium", d, "TyranoScript layout")

    # 11. AppImage
    for fn in entries:
        if fn.endswith(".AppImage") and os.path.isfile(os.path.join(d, fn)):
            return ("appimage", "native", "high", d, "AppImage bundle")

    # 12. Fallbacks
    if os.path.isfile(t):
        if t.lower().endswith(".exe") or is_windows_pe(t):
            arch = pe_arch(t)
            suffix = f" ({arch})" if arch else ""
            return ("exe", "proton", "low", d, f"Windows executable{suffix}")
        if os.access(t, os.X_OK):
            return ("elf", "native", "low", d, "Native Linux executable")

    if main_exe(d):
        return ("exe", "proton", "low", d, "Folder with Windows executable")
    if list_windows_exes(d):
        return ("exe", "proton", "low", d, "Folder with multiple Windows executables")

    return ("unknown", "ask", "low", d, "No recognizable game markers")


def _launch_target_from_detection(t: str, detected: tuple) -> str:
    engine, runner, _conf, root, _detail = detected
    if engine == "renpy-native":
        return renpy_launcher(root) or t
    if engine == "rpgmaker-mv":
        if runner == "proton" and os.path.isfile(t) and is_windows_pe(t):
            return os.path.abspath(t)
        return root
    if engine == "tyrano":
        return root
    if engine in (
        "renpy-windows",
        "unity-windows",
        "rpgmaker-2k",
        "rpgmaker-xp",
        "kirikiri",
        "electron",
        "godot-windows",
        "wolfrpg",
        "exe",
    ):
        if os.path.isfile(t) and is_windows_pe(t) and not is_helper_exe(t):
            return t
        return main_exe(root) or t
    if engine in ("unity-linux", "godot-linux", "appimage", "elf"):
        if os.path.isfile(t) and os.access(t, os.X_OK) and not is_windows_pe(t):
            return t
        try:
            for fn in sorted(os.listdir(root)):
                if fn.endswith(".AppImage"):
                    p = os.path.join(root, fn)
                    if os.path.isfile(p):
                        return p
            for fn in sorted(os.listdir(root)):
                low = fn.lower()
                if low.endswith((".exe", ".dll", ".so", ".pck")) or low.startswith("."):
                    continue
                p = os.path.join(root, fn)
                if os.path.isfile(p) and os.access(p, os.X_OK):
                    return p
        except OSError:
            pass
        return t
    return t


def reconcile(path: str | Path, runner: str) -> dict:
    """Reconcile a chosen `(path, runner)` pair and return `{runner, target, severity, message}`."""
    p = str(path or "").strip()
    if not p:
        return {"runner": runner, "target": p, "severity": "warn", "message": "No path given."}
    if not os.path.exists(p):
        return {"runner": runner, "target": p, "severity": "warn", "message": "Path does not exist."}

    engine, _drunner, _conf, root, _detail = detect_engine(p)
    out_runner = runner
    target = p
    sev = "ok"
    msg = ""

    if runner == "native":
        pe = os.path.isfile(p) and is_windows_pe(p)
        if not pe:
            target = launch_target(p) or p
            if os.path.isfile(target) and is_windows_pe(target):
                pe = True
        if pe or not os.path.isfile(target):
            if engine == "renpy-native":
                sh = renpy_launcher(root)
                if sh:
                    target = sh
                    sev = "info"
                    msg = f"Ren'Py title with a Linux runtime — using {os.path.basename(target)}."
                else:
                    out_runner = "proton"
                    target = main_exe(root) or p
                    sev = "info"
                    msg = "Ren'Py build without a Linux runtime — routed to Proton."
            elif engine in ("renpy-windows", "renpy-unknown"):
                out_runner = "proton"
                target = main_exe(root) or p
                sev = "info"
                msg = "Ren'Py Windows-only build — routed to Proton."
            elif pe:
                sev = "warn"
                msg = "That's a Windows .exe — the native runner only runs Linux binaries. Switch to Proton."
            else:
                sev = "warn"
                msg = "No Linux executable found here — point native at the launcher, or use Proton."
        elif target != p:
            sev = "info"
            msg = f"Using {os.path.basename(target)}."
    elif runner == "rpgmaker":
        if not os.path.isdir(p) and os.path.isdir(root):
            target = root
            sev = "info"
            msg = f"RPG Maker needs the game folder — using {os.path.basename(target)}."
    else:
        if not os.path.isfile(p):
            cand = main_exe(p)
            if cand:
                target = cand
                if target != p:
                    sev = "info"
                    msg = f"Using {os.path.basename(target)}."

    return {"runner": out_runner, "target": target, "severity": sev, "message": msg}


def launch_target(path: str | Path) -> str:
    """Resolve the exact path that should be passed to the runner for *path*."""
    t = str(path or "").strip()
    if not t:
        return ""
    return _launch_target_from_detection(t, detect_engine(t))


def _launch_candidates_from_detection(t: str, detected: tuple) -> list[dict]:
    engine, _runner, _conf, root, _detail = detected
    if not root or not os.path.isdir(root):
        return []

    exes = list_windows_exes(root)
    # Sort non-stock `.exe`s (e.g. Game_en.exe) before stock Game.exe so patches are prominent.
    ordered_exes = sorted(exes, key=lambda p: (os.path.basename(p).lower() == "game.exe", os.path.basename(p).lower()))

    if engine == "rpgmaker-mv":
        non_wv2_exes = [p for p in ordered_exes if not is_webview2_exe(p)]
        alts = [p for p in non_wv2_exes if os.path.basename(p).lower() != "game.exe"]
        if not alts and len(non_wv2_exes) <= 1:
            return []
        wr = find_rpgmaker_web_root(root)
        core = wr[1] if wr else "MV"
        cands = [{"label": f"RPG Maker {core} (Linux)", "path": root, "runner": "rpgmaker"}]
        for exe in non_wv2_exes:
            cands.append({"label": f"{os.path.basename(exe)} (Proton)", "path": exe, "runner": "proton"})
        return cands

    if engine == "renpy-native":
        sh = renpy_launcher(root)
        if sh and len(ordered_exes) > 1:
            cands = [{"label": f"{os.path.basename(sh)} (Linux)", "path": sh, "runner": "native"}]
            for exe in ordered_exes:
                cands.append({"label": f"{os.path.basename(exe)} (Proton)", "path": exe, "runner": "proton"})
            return cands
        return []

    if len(ordered_exes) > 1:
        return [{"label": f"{os.path.basename(exe)} (Proton)", "path": exe, "runner": "proton"} for exe in ordered_exes]
    return []


def launch_candidates(path: str | Path) -> list[dict]:
    """Return selectable launch targets `{label, path, runner}` when multiple exist.

    Covers RPG Maker MV/MZ folders with patched/translated executables (e.g. `Game_en.exe`
    alongside `Game.exe`) as well as multi-executable Windows/Ren'Py folders.
    """
    t = str(path or "").strip()
    if not t or not os.path.exists(t):
        return []
    return _launch_candidates_from_detection(t, detect_engine(t))


def detect_summary(path: str | Path) -> dict:
    """Full structured detection result for the GUI and CLI."""
    t = str(path or "").strip()
    detected = detect_engine(path)
    engine, runner, confidence, root, detail = detected
    target = _launch_target_from_detection(t, detected) if t else ""
    arch = pe_arch(target) if target and os.path.isfile(target) else ""
    is_rpgmaker = engine == "rpgmaker-mv"
    is_renpy = engine in ("renpy-native", "renpy-windows", "renpy-unknown")
    cands = _launch_candidates_from_detection(t, detected) if (t and os.path.exists(t)) else []
    suggested_name = ""
    if t and os.path.exists(t):
        from . import catalog_local as _cat_local
        folder_base = os.path.basename((root or (t if os.path.isdir(t) else os.path.dirname(t))).rstrip(os.sep))
        local_meta = _cat_local.detect_local_metadata(target or t, runner if runner != "ask" else "", folder_base)
        suggested_name = str(local_meta.get("acronym_title") or local_meta.get("engine_title") or "").strip()
    return {
        "engine": engine,
        "runner": runner,
        "confidence": confidence,
        "root": root,
        "detail": detail,
        "target": target,
        "arch": arch,
        "candidates": cands,
        "suggested_name": suggested_name,
        "supports_rpgmaker_tools": is_rpgmaker,
        "supports_renpy_tools": is_renpy,
    }


def _is_likely_unmounted_drive(missing_folder: str) -> bool:
    """True when *missing_folder* appears to reside on an unmounted removable/external drive."""
    anc = os.path.normpath(os.path.abspath(missing_folder))
    while anc and not os.path.exists(anc):
        parent = os.path.dirname(anc)
        if parent == anc:
            return True
        anc = parent
    if not anc or anc in ("/", "/mnt", "/media", "/run/media"):
        return True
    for prefix in ("/mnt/", "/media/", "/run/media/"):
        if anc.startswith(prefix):
            try:
                if not os.listdir(anc):
                    return True
            except OSError:
                return True
    return False


def _is_under_dir(child: str, parent: str) -> bool:
    try:
        common = os.path.commonpath([parent, child])
    except ValueError:
        return False
    return common == parent and child != parent


def _iter_game_dirs(parent_dir: str, max_depth: int = 2) -> tuple[list[tuple[str, str, tuple]], list[str]]:
    """Discover game folders beneath *parent_dir*.

    Returns `(found, skipped)` where each item in `found` is
    `(display_name, detected_root, detect_tuple)`.
    """
    found: list[tuple[str, str, tuple]] = []
    skipped: list[str] = []
    seen_roots: set[str] = set()

    def _walk(cur_dir: str, depth: int, wrapper_name: str = "") -> bool:
        try:
            entries = sorted(os.listdir(cur_dir))
        except OSError:
            return False
        any_found = False
        for fn in entries:
            if fn.startswith(".") or fn.lower() in _SCAN_IGNORED_DIRS:
                continue
            sub = os.path.join(cur_dir, fn)
            if not os.path.isdir(sub):
                continue
            detected = detect_engine(sub)
            engine, _runner, _conf, root, _detail = detected
            if engine != "unknown":
                real_root = os.path.normpath(os.path.abspath(root or sub))
                if real_root not in seen_roots:
                    seen_roots.add(real_root)
                    base_name = os.path.basename(real_root)
                    if wrapper_name and base_name.lower() in _GENERIC_INNER_DIRS:
                        disp_name = wrapper_name
                    else:
                        disp_name = base_name
                    found.append((disp_name, real_root, detected))
                any_found = True
            elif depth < max_depth:
                child_wrapper = wrapper_name or fn
                if _walk(sub, depth + 1, child_wrapper):
                    any_found = True
                elif depth == 1:
                    skipped.append(fn)
            elif depth == 1:
                skipped.append(fn)
        return any_found

    _walk(parent_dir, 1)
    return found, skipped


def scan_folder(parent_dir: str | Path, games: dict | None = None, max_depth: int = 2) -> dict:
    """Analyze *parent_dir* for game subfolders, duplicates, and removed library entries."""
    raw = str(parent_dir or "").strip()
    if not raw or not os.path.isdir(raw):
        return {"ok": False, "error": f"Folder does not exist: {raw or '(empty)'}"}

    norm_parent = os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(raw))))
    if games is None:
        from . import store
        games = store.load_games()
    if not isinstance(games, dict):
        games = {}

    # 1. Resolve duplicate library entries & removed/missing entries
    def _entry_key_path(entry: dict) -> str:
        p = str(entry.get("path", "") or "").strip()
        if not p:
            return ""
        return os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(p))))

    def _entry_key_folder(entry: dict) -> str:
        runner = str(entry.get("runner", "proton") or "proton")
        p = str(entry.get("path", "") or "").strip()
        if not p:
            return ""
        f = game_folder_for(runner, p)
        if not f:
            return ""
        return os.path.normpath(os.path.realpath(os.path.abspath(os.path.expanduser(f))))

    # Sort deterministically, preferring entries whose path currently exists on disk.
    sorted_items = sorted(
        ((gid, g) for gid, g in games.items() if isinstance(g, dict)),
        key=lambda kv: (not os.path.exists(str(kv[1].get("path", "") or "")), kv[0]),
    )

    kept_by_path: dict[str, tuple[str, dict]] = {}
    kept_by_folder: dict[str, tuple[str, dict]] = {}
    dup_gids: set[str] = set()
    duplicate_entries: list[dict] = []

    for gid, g in sorted_items:
        ep = _entry_key_path(g)
        ef = _entry_key_folder(g)
        keeper = None
        if ep and ep in kept_by_path:
            keeper = kept_by_path[ep]
        elif ef and _is_under_dir(ef, norm_parent) and ef in kept_by_folder:
            keeper = kept_by_folder[ef]
        if keeper is not None:
            kept_gid, kept_g = keeper
            dup_gids.add(gid)
            duplicate_entries.append({
                "gid": gid,
                "name": str(g.get("name") or gid),
                "path": str(g.get("path") or ""),
                "runner": str(g.get("runner") or "proton"),
                "kept_gid": kept_gid,
                "kept_name": str(kept_g.get("name") or kept_gid),
            })
            continue
        if ep:
            kept_by_path[ep] = (gid, g)
        if ef:
            kept_by_folder[ef] = (gid, g)

    removed: list[dict] = []
    removed_gids: set[str] = set()
    missing_exe_folders: set[str] = set()
    existing_paths: set[str] = set()
    existing_folders: set[str] = set()

    for gid, g in sorted(
        ((gid, g) for gid, g in games.items() if isinstance(g, dict)),
        key=lambda kv: kv[0],
    ):
        if gid in dup_gids:
            continue
        ep_raw = str(g.get("path", "") or "").strip()
        ep = _entry_key_path(g)
        ef = _entry_key_folder(g)
        under_parent = bool(ef) and _is_under_dir(ef, norm_parent)
        folder_exists = bool(ef) and os.path.isdir(ef)
        path_exists = bool(ep_raw) and os.path.exists(ep_raw)

        if under_parent and not folder_exists:
            removed.append({
                "gid": gid,
                "name": str(g.get("name") or gid),
                "path": ep_raw,
                "folder": ef,
                "runner": str(g.get("runner") or "proton"),
                "reason": "folder_removed",
            })
            removed_gids.add(gid)
            continue
        if under_parent and not path_exists:
            removed.append({
                "gid": gid,
                "name": str(g.get("name") or gid),
                "path": ep_raw,
                "folder": ef,
                "runner": str(g.get("runner") or "proton"),
                "reason": "missing_executable",
            })
            removed_gids.add(gid)
            missing_exe_folders.add(ef)
            continue
        if not under_parent and ef and not folder_exists and not _is_likely_unmounted_drive(ef):
            removed.append({
                "gid": gid,
                "name": str(g.get("name") or gid),
                "path": ep_raw,
                "folder": ef,
                "runner": str(g.get("runner") or "proton"),
                "reason": "folder_removed",
            })
            removed_gids.add(gid)
            continue

        if ep:
            existing_paths.add(ep)
        if ef:
            existing_folders.add(ef)

    # 2. Discover candidate game subfolders
    found, skipped = _iter_game_dirs(norm_parent, max_depth=max_depth)
    if not found:
        parent_det = detect_engine(norm_parent)
        if parent_det[0] != "unknown" and parent_det[2] in ("high", "medium"):
            real_root = os.path.normpath(os.path.abspath(parent_det[3] or norm_parent))
            found = [(os.path.basename(real_root), real_root, parent_det)]
            skipped = []

    ready: list[dict] = []
    needs_selection: list[dict] = []
    already_in_library: list[dict] = []

    for disp_name, root, detected in found:
        engine, _det_runner, confidence, _det_root, detail = detected
        real_root = os.path.normpath(os.path.realpath(os.path.abspath(root)))

        if real_root in existing_folders and real_root not in missing_exe_folders:
            already_in_library.append({
                "folder_name": disp_name,
                "folder": root,
                "engine": engine,
            })
            continue

        # Directive 1: Native Linux (including Ren'Py with Linux runtime, Unity/Godot Linux, AppImage)
        if engine in ("renpy-native", "unity-linux", "godot-linux", "appimage", "elf"):
            target = _launch_target_from_detection(root, detected)
            if target and os.path.isfile(target) and not is_windows_pe(target):
                real_tgt = os.path.normpath(os.path.realpath(os.path.abspath(target)))
                if real_tgt in existing_paths:
                    already_in_library.append({"folder_name": disp_name, "folder": root, "engine": engine})
                    continue
                ready.append({
                    "name": disp_name,
                    "folder_name": disp_name,
                    "folder": root,
                    "engine": engine,
                    "detail": detail,
                    "confidence": confidence,
                    "runner": "native",
                    "target": target,
                    "status": "ready",
                })
                continue

        # Directive 2: Browser-based RPG Maker MV/MZ and TyranoScript -> Linux rpgmaker runner
        if engine in ("rpgmaker-mv", "tyrano"):
            ready.append({
                "name": disp_name,
                "folder_name": disp_name,
                "folder": root,
                "engine": engine,
                "detail": detail,
                "confidence": confidence,
                "runner": "rpgmaker",
                "target": root,
                "status": "ready",
            })
            continue

        # Directive 3: Windows / Proton engines
        exes = _rank_windows_exes(root, list_windows_exes(root))
        if not exes:
            skipped.append(disp_name)
            continue
        if len(exes) == 1:
            exe = exes[0]
            real_exe = os.path.normpath(os.path.realpath(os.path.abspath(exe)))
            if real_exe in existing_paths:
                already_in_library.append({"folder_name": disp_name, "folder": root, "engine": engine})
                continue
            ready.append({
                "name": disp_name,
                "folder_name": disp_name,
                "folder": root,
                "engine": engine,
                "detail": detail,
                "confidence": confidence,
                "runner": "proton",
                "target": exe,
                "status": "ready",
            })
            continue

        # Multiple Windows executables: queue for continuous popup selection
        cands = []
        for idx, exe in enumerate(exes):
            base = os.path.basename(exe)
            arch = pe_arch(exe)
            try:
                size_bytes = os.path.getsize(exe)
            except OSError:
                size_bytes = 0
            tier = _exe_rank_tier(root, exe)
            label = f"{base} ({arch})" if arch else base
            cands.append({
                "filename": base,
                "label": label,
                "path": exe,
                "runner": "proton",
                "arch": arch,
                "size_bytes": size_bytes,
                "recommended": (idx == 0 and tier in (0, 1)),
            })
        needs_selection.append({
            "name": disp_name,
            "folder_name": disp_name,
            "folder": root,
            "engine": engine,
            "detail": detail,
            "confidence": confidence,
            "runner": "proton",
            "target": "",
            "status": "needs_selection",
            "candidates": cands,
        })

    # 3. Collapse sibling un-cataloged folders & detect version upgrades against library entries.
    from . import catalog_local as _cat_local
    from . import upgrade as _upgrade

    def _item_sort_key(it: dict):
        ver = str(it.get("version") or "")
        folder = str(it.get("folder") or "")
        try:
            mtime = os.path.getmtime(folder) if folder and os.path.isdir(folder) else 0.0
        except OSError:
            mtime = 0.0
        return ver, mtime

    def _pick_newer_item(items: list[dict]) -> dict:
        best = items[0]
        for cand in items[1:]:
            bv, bm = _item_sort_key(best)
            cv, cm = _item_sort_key(cand)
            vcmp = _upgrade.compare_versions(bv, cv)
            if vcmp == 1 or (vcmp in (0, None) and cm > bm):
                best = cand
        return best

    item_metas: dict[int, dict] = {}

    def _item_group_key(it: dict) -> str:
        folder = str(it.get("folder") or "")
        runner = str(it.get("runner") or "proton")
        name = str(it.get("name") or "")
        meta = _cat_local.detect_local_metadata(it.get("target") or folder, runner, name)
        item_metas[id(it)] = meta
        it["version"] = str(meta.get("detected_version") or "").strip()
        better_name = str(meta.get("acronym_title") or "").strip()
        if better_name and _cat_local._is_short_acronym(_cat_local._clean_title(name)):
            it["name"] = better_name
        if meta.get("dlsite_code"):
            return "dlsite:" + str(meta["dlsite_code"]).upper()
        keys = _upgrade.title_keys(meta.get("engine_title") or meta.get("clean_title") or name)
        if not keys:
            return ""
        return "title:" + sorted(keys, key=lambda k: (-len(k), k))[0]

    # Attach detected versions and collapse duplicate sibling folders in ready.
    ready_groups: dict[str, list[dict]] = {}
    ungrouped_ready: list[dict] = []
    for it in ready:
        gk = _item_group_key(it)
        if gk:
            ready_groups.setdefault(gk, []).append(it)
        else:
            ungrouped_ready.append(it)

    collapsed_ready: list[dict] = list(ungrouped_ready)
    for _gk, group in ready_groups.items():
        if len(group) == 1:
            collapsed_ready.append(group[0])
            continue
        winner = _pick_newer_item(group)
        older_folders = []
        for other in group:
            if other is winner:
                continue
            of = str(other.get("folder") or "")
            if not of or of == winner.get("folder"):
                continue
            sv = _upgrade.detect_folder_saves(
                of, str(other.get("runner") or ""), str(winner.get("folder") or ""), str(winner.get("runner") or "")
            )
            older_folders.append({
                "folder": of,
                "folder_name": str(other.get("folder_name") or os.path.basename(of)),
                "runner": str(other.get("runner") or "proton"),
                "version": str(other.get("version") or ""),
                "saves": sv,
            })
        if older_folders:
            winner["older_folders"] = older_folders
        collapsed_ready.append(winner)

    ready = collapsed_ready

    # Match discovered items against existing library entries (including archived and removed).
    lib_index = _upgrade.build_library_index(games)
    upgrades: list[dict] = []
    upgraded_gids: set[str] = set()
    final_ready: list[dict] = []

    for it in ready:
        target = str(it.get("target") or it.get("folder") or "")
        runner = str(it.get("runner") or "proton")
        name = str(it.get("name") or "")
        m = _upgrade.match_existing_game(
            target, runner=runner, name=name, games=games, skip_gids=upgraded_gids,
            library_index=lib_index, local_meta=item_metas.get(id(it)),
        )
        if m.get("matched") and (
            m.get("relation") in ("upgrade", "relink", "possible_upgrade")
            or m.get("existing_archived")
            or m.get("gid") in removed_gids
        ):
            mgid = str(m["gid"])
            upgraded_gids.add(mgid)
            upgrades.append({
                "gid": mgid,
                "existing_name": m["existing_name"],
                "existing_runner": m["existing_runner"],
                "existing_path": m["existing_path"],
                "existing_archived": bool(m["existing_archived"]),
                "old_folder": m["old_folder"],
                "old_folder_exists": bool(m["old_folder_exists"]),
                "old_version": m["old_version"],
                "new_folder": m["new_folder"],
                "target": target,
                "runner": runner,
                "engine": str(it.get("engine") or ""),
                "detail": str(it.get("detail") or ""),
                "new_version": m["new_version"],
                "relation": m["relation"],
                "match_reason": m["match_reason"],
                "saves": m["saves"],
                "merge_remove_gid": "",
                "older_folders": it.get("older_folders") or [],
            })
        else:
            final_ready.append(it)

    ready = final_ready

    # Also check needs_selection items (using their recommended candidate target).
    final_needs_sel: list[dict] = []
    for it in needs_selection:
        cands = it.get("candidates") or []
        rec_path = cands[0]["path"] if cands else str(it.get("folder") or "")
        rec_runner = cands[0].get("runner", "proton") if cands else str(it.get("runner") or "proton")
        name = str(it.get("name") or "")
        m = _upgrade.match_existing_game(
            rec_path, runner=rec_runner, name=name, games=games, skip_gids=upgraded_gids,
            library_index=lib_index,
        )
        if m.get("matched") and (
            m.get("relation") in ("upgrade", "relink", "possible_upgrade")
            or m.get("existing_archived")
            or m.get("gid") in removed_gids
        ):
            mgid = str(m["gid"])
            upgraded_gids.add(mgid)
            upgrades.append({
                "gid": mgid,
                "existing_name": m["existing_name"],
                "existing_runner": m["existing_runner"],
                "existing_path": m["existing_path"],
                "existing_archived": bool(m["existing_archived"]),
                "old_folder": m["old_folder"],
                "old_folder_exists": bool(m["old_folder_exists"]),
                "old_version": m["old_version"],
                "new_folder": m["new_folder"],
                "target": rec_path,
                "runner": rec_runner,
                "engine": str(it.get("engine") or ""),
                "detail": str(it.get("detail") or ""),
                "new_version": m["new_version"],
                "relation": m["relation"],
                "match_reason": m["match_reason"],
                "saves": m["saves"],
                "merge_remove_gid": "",
                "older_folders": [],
            })
        else:
            final_needs_sel.append(it)

    needs_selection = final_needs_sel

    # Detect existing duplicate-version pairs already in the library (e.g. archived v0.6b + installed v0.7).
    lib_by_gid: dict[str, tuple] = {}
    ordered_gids: list[str] = []
    records = lib_index["records"]
    for gid in sorted(records.keys()):
        if gid in upgraded_gids or gid in dup_gids:
            continue
        rec = records[gid]
        g = rec["game"]
        ef = rec["ef_real"]
        ep = rec["ep_real"]
        archived = rec["archived"]
        exists = bool(ep) and os.path.exists(ep)
        under = bool(ef) and _is_under_dir(ef, norm_parent)
        lib_by_gid[gid] = (gid, g, ef, ep, archived, exists, under, rec["identity"], rec["version"], rec["richness"])
        ordered_gids.append(gid)

    by_dlsite = lib_index["by_dlsite"]
    by_provider_id = lib_index["by_provider_id"]
    by_title_key = lib_index["by_title_key"]
    paired_gids: set[str] = set()
    for gid_a in ordered_gids:
        if gid_a in paired_gids:
            continue
        item_a = lib_by_gid[gid_a]
        _, ga, ef_a, ep_a, arch_a, ex_a, under_a, id_a, ver_a, rich_a = item_a
        peer_gids: set[str] = set()
        for code in id_a["dlsite_codes"]:
            peer_gids.update(by_dlsite.get(code, ()))
        for pid in id_a["provider_ids"]:
            peer_gids.update(by_provider_id.get(pid, ()))
        for tk in id_a["title_keys"]:
            peer_gids.update(by_title_key.get(tk, ()))
        peers = sorted(p for p in peer_gids if p > gid_a and p in lib_by_gid and p not in paired_gids)
        for gid_b in peers:
            item_b = lib_by_gid[gid_b]
            _, gb, ef_b, ep_b, arch_b, ex_b, under_b, id_b, ver_b, rich_b = item_b
            if not (under_a or under_b):
                continue
            if ef_a and ef_b and ef_a == ef_b:
                continue
            reason = ""
            if id_a["dlsite_codes"] and (id_a["dlsite_codes"] & id_b["dlsite_codes"]):
                reason = "dlsite_code"
            elif id_a["provider_ids"] and (id_a["provider_ids"] & id_b["provider_ids"]):
                reason = "provider_id"
            elif id_a["title_keys"] and (id_a["title_keys"] & id_b["title_keys"]):
                reason = "title_match"
            if not reason:
                continue

            vcmp = _upgrade.compare_versions(ver_a, ver_b)
            # Only pair when one is missing/archived while the other exists, or versions strictly differ.
            if not ((ex_a != ex_b) or (arch_a != arch_b) or (vcmp in (1, -1))):
                continue

            # Determine which entry holds the NEWER installed path on disk.
            if ex_a and not ex_b:
                new_item, old_item = item_a, item_b
                new_ver, old_ver = ver_a, ver_b
            elif ex_b and not ex_a:
                new_item, old_item = item_b, item_a
                new_ver, old_ver = ver_b, ver_a
            elif arch_a and not arch_b and ex_b:
                new_item, old_item = item_b, item_a
                new_ver, old_ver = ver_b, ver_a
            elif arch_b and not arch_a and ex_a:
                new_item, old_item = item_a, item_b
                new_ver, old_ver = ver_a, ver_b
            elif vcmp == 1:
                new_item, old_item = item_b, item_a
                new_ver, old_ver = ver_b, ver_a
            elif vcmp == -1:
                new_item, old_item = item_a, item_b
                new_ver, old_ver = ver_a, ver_b
            else:
                continue

            new_gid, new_g, new_ef, _new_ep, _new_arch, new_ex, _new_under, _, _, rich_new = new_item
            old_gid, old_g, old_ef, _old_ep, old_arch, _old_ex, _old_under, _, _, rich_old = old_item
            if not new_ex:
                continue

            # Keep the richer-catalog gid (e.g. archived game with F95zone metadata) and remove the redundant one.
            if rich_old > rich_new:
                keep_gid, keep_g, merge_remove = old_gid, old_g, new_gid
            else:
                keep_gid, keep_g, merge_remove = new_gid, new_g, old_gid

            old_exists = bool(old_ef) and os.path.isdir(old_ef) and not _upgrade._is_same_or_nested(old_ef, new_ef)
            saves = (
                _upgrade.detect_folder_saves(
                    old_ef, str(old_g.get("runner") or ""), new_ef, str(new_g.get("runner") or "")
                )
                if old_exists
                else {"total_files": 0, "total_bytes": 0, "locations": [], "summary": ""}
            )
            vcmp_eff = _upgrade.compare_versions(old_ver, new_ver)
            relation = "upgrade" if vcmp_eff == 1 else ("relink" if (old_arch or not old_exists) else "possible_upgrade")

            paired_gids.add(gid_a)
            paired_gids.add(gid_b)
            upgraded_gids.add(old_gid)
            upgraded_gids.add(new_gid)
            upgrades.append({
                "gid": keep_gid,
                "existing_name": str(keep_g.get("name") or keep_gid),
                "existing_runner": str(old_g.get("runner") or "proton"),
                "existing_path": str(old_g.get("path") or ""),
                "existing_archived": bool(old_arch),
                "old_folder": old_ef,
                "old_folder_exists": old_exists,
                "old_version": old_ver,
                "new_folder": new_ef,
                "target": str(new_g.get("path") or ""),
                "runner": str(new_g.get("runner") or "proton"),
                "engine": "",
                "detail": str(new_g.get("name") or new_gid),
                "new_version": new_ver,
                "relation": relation,
                "match_reason": reason,
                "saves": saves,
                "merge_remove_gid": merge_remove,
                "older_folders": [],
            })
            break

    if upgraded_gids:
        removed = [r for r in removed if r.get("gid") not in upgraded_gids]
        duplicate_entries = [
            d for d in duplicate_entries
            if d.get("gid") not in upgraded_gids and d.get("kept_gid") not in upgraded_gids
        ]

    return {
        "ok": True,
        "parent": norm_parent,
        "ready": ready,
        "needs_selection": needs_selection,
        "upgrades": upgrades,
        "removed": removed,
        "duplicate_entries": duplicate_entries,
        "already_in_library": already_in_library,
        "skipped": skipped,
    }
