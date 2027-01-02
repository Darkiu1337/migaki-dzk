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
    """Delegate to `core.scanner.scan_folder` (kept here for backwards compatibility)."""
    from . import scanner
    return scanner.scan_folder(parent_dir, games=games, max_depth=max_depth)
