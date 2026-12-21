"""Pure-Python game engine detection, launch target resolution, and runner reconciliation.

Replaces the old bash round-trip (`core/system.py -> bash migaki-lib.sh -> python3`)
with direct filesystem + PE header inspection, giving both the C++ GUI and the
bash TUI/runners a single fast, testable implementation.
"""
from __future__ import annotations

import os
import struct
from pathlib import Path

_HELPER_PREFIXES = (
    "unitycrashhandler",
    "notification_helper",
    "nwjc",
    "payload",
    "vcredist",
    "dxsetup",
    "dotnetfx",
    "crashpad_handler",
    "crash_reporter",
)
_HELPER_SUBSTRINGS = ("uninstall", "setup")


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


def _is_alternate_rpgmaker_exe(path: str | Path) -> bool:
    """True for a non-stock Windows `.exe` inside an RPG Maker folder (e.g. `Game_en.exe`)."""
    p = str(path or "")
    if not p or not os.path.isfile(p):
        return False
    base = os.path.basename(p).lower()
    return base.endswith(".exe") and base != "game.exe" and not is_helper_exe(p) and is_windows_pe(p)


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

    # 1. RPG Maker MV / MZ (Chromium/NW.js)
    www_idx = os.path.join(d, "www", "index.html")
    if os.path.isfile(www_idx) and (
        os.path.isfile(os.path.join(d, "www", "js", "rpg_core.js"))
        or os.path.isfile(os.path.join(d, "www", "js", "rmmz_core.js"))
    ):
        core = "MZ" if os.path.isfile(os.path.join(d, "www", "js", "rmmz_core.js")) else "MV"
        if _is_alternate_rpgmaker_exe(t):
            return ("rpgmaker-mv", "proton", "high", d, f"RPG Maker {core} ({os.path.basename(t)})")
        alts = [os.path.basename(p) for p in list_windows_exes(d) if os.path.basename(p).lower() != "game.exe"]
        if alts:
            return ("rpgmaker-mv", "rpgmaker", "high", d, f"RPG Maker {core} (+ {', '.join(alts)})")
        return ("rpgmaker-mv", "rpgmaker", "high", d, f"RPG Maker {core}")

    root_idx = os.path.join(d, "index.html")
    if os.path.isfile(root_idx) and (
        os.path.isfile(os.path.join(d, "js", "rpg_core.js"))
        or os.path.isfile(os.path.join(d, "js", "rmmz_core.js"))
    ):
        core = "MZ" if os.path.isfile(os.path.join(d, "js", "rmmz_core.js")) else "MV"
        if base == "www":
            return ("rpgmaker-mv", "rpgmaker", "high", os.path.dirname(d), f"RPG Maker {core} (www/ depth)")
        if _is_alternate_rpgmaker_exe(t):
            return ("rpgmaker-mv", "proton", "high", d, f"RPG Maker {core} ({os.path.basename(t)})")
        alts = [os.path.basename(p) for p in list_windows_exes(d) if os.path.basename(p).lower() != "game.exe"]
        if alts:
            return ("rpgmaker-mv", "rpgmaker", "high", d, f"RPG Maker {core} (+ {', '.join(alts)})")
        return ("rpgmaker-mv", "rpgmaker", "high", d, f"RPG Maker {core} desktop export")

    # 2. RPG Maker XP / VX / VX Ace (RGSS)
    data_dir = os.path.join(d, "Data")
    if os.path.isdir(data_dir) and _has_ext(data_dir, (".rxdata", ".rvdata", ".rvdata2")):
        if os.path.isfile(os.path.join(d, "Game.ini")):
            return ("rpgmaker-xp", "proton", "high", d, "RPG Maker RGSS (XP/VX/VXAce) — runs best under Proton")
        return ("rpgmaker-xp", "proton", "medium", d, "RPG Maker RGSS data without Game.ini")

    # 3. Ren'Py (native Linux or Windows)
    rp_root = _find_renpy_root(d)
    if rp_root:
        if renpy_launcher(rp_root):
            return ("renpy-native", "native", "high", rp_root, "Ren'Py with Linux runtime")
        if main_exe(rp_root):
            return ("renpy-windows", "proton", "high", rp_root, "Ren'Py Windows build (ANGLE/DXVK under Proton)")
        return ("renpy-unknown", "ask", "low", rp_root, "Ren'Py layout, no runnable launcher found")

    # 4. Unity
    try:
        entries = sorted(os.listdir(d))
    except OSError:
        entries = []
    data_dirs = [fn for fn in entries if fn.endswith("_Data") and os.path.isdir(os.path.join(d, fn))]
    if data_dirs:
        if (
            os.path.isfile(os.path.join(d, "GameAssembly.dll"))
            or os.path.isdir(os.path.join(d, "MonoBleedingEdge"))
            or os.path.isfile(os.path.join(d, "UnityPlayer.dll"))
        ):
            if main_exe(d):
                return ("unity-windows", "proton", "high", d, "Unity Windows bundle")
        elf = ""
        for fn in entries:
            if fn.lower().endswith((".x86_64", ".x86")):
                p = os.path.join(d, fn)
                if os.path.isfile(p):
                    elf = p
                    break
        if not elf:
            for fn in entries:
                p = os.path.join(d, fn)
                if os.path.isfile(p) and os.access(p, os.X_OK) and "." not in fn:
                    elf = p
                    break
        if elf:
            return ("unity-linux", "native", "high", d, "Unity Linux bundle")

    # 5. Godot
    if _has_ext(d, (".pck",)):
        if main_exe(d):
            return ("godot-windows", "proton", "medium", d, "Godot .pck + Windows executable")
        return ("godot", "ask", "low", d, "Godot data without clear launcher")

    # 6. Electron / Chromium app
    res_dir = os.path.join(d, "resources")
    if os.path.isdir(res_dir) and _has_ext(res_dir, (".asar",)):
        return ("electron", "proton", "medium", d, "Electron bundle")

    # 7. KiriKiri visual novels
    if os.path.isfile(os.path.join(d, "data.xp3")) and main_exe(d):
        return ("kirikiri", "proton", "high", d, "KiriKiri visual novel (DirectX)")

    # 8. TyranoBuilder / TyranoScript
    if (
        os.path.isdir(os.path.join(d, "tyrano"))
        and os.path.isdir(os.path.join(d, "data"))
        and os.path.isfile(os.path.join(d, "index.html"))
    ):
        return ("tyrano", "rpgmaker", "medium", d, "TyranoScript layout")

    # 9. AppImage
    for fn in entries:
        if fn.endswith(".AppImage") and os.path.isfile(os.path.join(d, fn)):
            return ("appimage", "native", "high", d, "AppImage bundle")

    # 10. Fallbacks
    if os.path.isfile(t):
        if t.lower().endswith(".exe") or is_windows_pe(t):
            arch = pe_arch(t)
            suffix = f" ({arch})" if arch else ""
            return ("exe", "proton", "low", d, f"Windows executable{suffix}")
        if os.access(t, os.X_OK):
            return ("elf", "native", "low", d, "Native Linux executable")

    if main_exe(d):
        return ("exe", "proton", "low", d, "Folder with Windows executable")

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
    if engine in ("renpy-windows", "unity-windows", "rpgmaker-xp", "kirikiri", "electron", "godot-windows", "exe"):
        if os.path.isfile(t) and is_windows_pe(t) and not is_helper_exe(t):
            return t
        return main_exe(root) or t
    if engine in ("unity-linux", "appimage", "elf"):
        if os.path.isfile(t) and os.access(t, os.X_OK) and not is_windows_pe(t):
            return t
        try:
            for fn in sorted(os.listdir(root)):
                if fn.endswith(".AppImage"):
                    p = os.path.join(root, fn)
                    if os.path.isfile(p):
                        return p
            for fn in sorted(os.listdir(root)):
                p = os.path.join(root, fn)
                if os.path.isfile(p) and os.access(p, os.X_OK) and not fn.lower().endswith(".exe"):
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
        alts = [p for p in ordered_exes if os.path.basename(p).lower() != "game.exe"]
        if not alts and len(ordered_exes) <= 1:
            return []
        core = "MZ" if (
            os.path.isfile(os.path.join(root, "www", "js", "rmmz_core.js"))
            or os.path.isfile(os.path.join(root, "js", "rmmz_core.js"))
        ) else "MV"
        cands = [{"label": f"RPG Maker {core} (Linux)", "path": root, "runner": "rpgmaker"}]
        for exe in ordered_exes:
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
    return {
        "engine": engine,
        "runner": runner,
        "confidence": confidence,
        "root": root,
        "detail": detail,
        "target": target,
        "arch": arch,
        "candidates": cands,
        "supports_rpgmaker_tools": is_rpgmaker,
        "supports_renpy_tools": is_renpy,
    }
