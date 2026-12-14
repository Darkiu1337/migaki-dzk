"""Build launch argv & environment for Proton, RPG Maker, Native, Gamescope, and Translation."""
from __future__ import annotations

import os
import sys

from . import paths, system, upscale


def gpu_vendor(name):
    """Vendor token (nvidia|amd|intel) for a GPU display name, or '' when auto/unknown."""
    if not name or name.startswith("auto"):
        return ""
    if "NVIDIA" in name:
        return "nvidia"
    if any(k in name for k in ("AMD", "ATI", "Radeon")):
        return "amd"
    if "Intel" in name:
        return "intel"
    return ""


def gpu_icd(name):
    if not name or name.startswith("auto"):
        return "auto"
    if "NVIDIA" in name:
        return "nvidia"
    if any(k in name for k in ("AMD", "ATI", "Radeon")):
        return "amd"
    if "Intel" in name:
        return "intel"
    return "auto"


def _vn_engine(engine):
    return "tyrano" if engine == "tyrano" else "textractor"


def run_mode(game, gid=None, unfiltered=False):
    """Accurate human description of what a launch will actually apply."""
    if unfiltered:
        return "unfiltered A/B (no shaders, no overlay, no upscale)"
    parts = []
    if not filter_disabled(game):
        parts.append(f"shaders {game.get('variant', 'L')}")
    if game.get("upscale") == "1":
        flt = upscale.filter_for(gid) if gid else upscale.DEFAULT_FILTER
        label = upscale.FILTER_LABELS.get(flt, flt)
        parts.append(f"2x upscale ({label})")
    if not parts:
        parts.append("unfiltered")
    if game.get("hud") == "1":
        parts.append("overlay on")
    return " + ".join(parts)


def build_command(game, gid=None):
    """Argv for a library entry (mirrors the bash runners)."""
    runner = game["runner"]
    variant = game.get("variant", "L")
    fps = game.get("fps", "off")
    hud = game.get("hud", "0")
    gpu = game.get("gpu", "auto (discrete GPU preferred)")
    pmode = game.get("prefix_mode", "shared")
    lang = game.get("lang", "")
    wow64 = game.get("wow64", "")
    wayland = game.get("wayland", "")
    renpy_renderer = (game.get("renpy_renderer") or "").strip()
    gl_mode = (game.get("gl_mode") or "zink").strip()
    path = game["path"]

    if runner == "proton":
        argv = [
            os.path.join(paths.SCRIPTS_DIR, "proton-migaki.sh"),
            "--variant", variant,
            "--fps", fps,
            "--prefix-mode", pmode if pmode in ("shared", "game") else "shared",
        ]
        if wow64 == "0":
            argv.append("--no-wow64")
        elif wow64 == "1":
            argv.append("--wow64")
        if wayland == "1":
            argv.append("--wayland")
        elif wayland == "0":
            argv.append("--no-wayland")
        if hud == "1":
            argv.append("--hud")
        if lang:
            argv += ["--lang", lang]
        if renpy_renderer and renpy_renderer != "auto":
            argv += ["--renpy-renderer", renpy_renderer]
        if gpu and not gpu.startswith("auto"):
            argv += ["--dxvk-device", gpu]
        argv.append(path)
    elif runner == "rpgmaker":
        argv = [
            os.path.join(paths.SCRIPTS_DIR, "rpgmaker-migaki.sh"),
            "--variant", variant,
            "--gpu", gpu_icd(gpu),
            "--fps", fps,
        ]
        if hud == "1":
            argv.append("--hud")
        argv += ["--gamepath", path]
    else:
        argv = [
            os.path.join(paths.SCRIPTS_DIR, "native-migaki.sh"),
            "--variant", variant,
            "--gl", gl_mode if gl_mode in ("zink", "auto") else "zink",
            "--gpu", gpu_icd(gpu),
            "--fps", fps,
        ]
        if hud == "1":
            argv.append("--hud")
        if lang:
            argv += ["--lang", lang]
        argv.append(path)

    return _with_upscale(game, gid, argv)


def _with_upscale(game, gid, argv):
    """Wrap a runner argv in `scripts/gamescope-migaki.sh` when upscale=1."""
    if game.get("upscale") != "1":
        return argv
    if gid and os.access(paths.GAMESCOPE_BIN, os.X_OK):
        wrapper = [
            os.path.join(paths.SCRIPTS_DIR, "gamescope-migaki.sh"),
            "--filter", upscale.filter_for(gid),
            "--gameid", gid,
        ]
        # Let vkBasalt shaders stack with gamescope 2x upscale when shaders are on.
        if not filter_disabled(game):
            wrapper.append("--restore")
        # Pass the chosen GPU's PCI vendor:device ID so gamescope composites on
        # the same GPU the game renders on instead of a hardcoded PCI ID.
        gpu = game.get("gpu", "")
        pci_id = system.gpu_pci_id(gpu)
        if pci_id:
            wrapper += ["--vk-device", pci_id]
        # Optional per-game gamescope arguments (space separated), e.g.
        # `--force-grab-cursor` for titles that need pointer confinement.
        gs_args = (game.get("gamescope_args") or "").strip()
        if gs_args:
            wrapper += ["--gs-args", gs_args]
        wrapper.append("--")
        return wrapper + argv
    print(
        "warning: upscale requested but gamescope is not installed — launching without the upscaler",
        file=sys.stderr,
    )
    return argv


def filter_disabled(game):
    """True when the entry asked for no shader chain (`shaders == '0'`)."""
    return game.get("shaders") == "0"


def disable_filter_env(env):
    """Scrub every inherited vkBasalt variable and set `DISABLE_VKBASALT=1`."""
    for var in paths.VKBASALT_ENV_VARS:
        env.pop(var, None)
    env["DISABLE_VKBASALT"] = "1"
    return env


def build_unfiltered_command(game, gid=None):
    """A/B baseline: same runner, no MangoHud overlay, no gamescope wrapper."""
    baseline = dict(game)
    baseline["hud"] = "0"
    baseline["upscale"] = "0"
    return build_command(baseline, gid)


def build_translate_command(game, gid, setup=False):
    """Argv for a translation session (filter + text hook in one launch)."""
    tr = game.get("translate") or {}
    if game.get("runner") == "rpgmaker":
        argv = [
            os.path.join(paths.SCRIPTS_DIR, "rpgmaker-migaki.sh"),
            "--variant", game.get("variant", "L"),
            "--gpu", gpu_icd(game.get("gpu", "auto (discrete GPU preferred)")),
            "--fps", game.get("fps", "off"),
            "--translate", "--gameid", gid,
            "--gamepath", game["path"],
        ]
        if game.get("hud") == "1":
            argv.append("--hud")
        return argv

    argv = [
        os.path.join(paths.TRANSLATE_DIR, "vn-launch.sh"),
        "--exe", game["path"],
        "--gameid", gid,
        "--filter", game.get("variant", "L"),
        "--engine", _vn_engine(system.translate_engine(game.get("path", ""))),
    ]
    if game.get("wow64") == "0":
        argv.append("--no-wow64")
    elif game.get("wow64") == "1":
        argv.append("--wow64")
    if game.get("wayland") == "1":
        argv.append("--wayland")
    elif game.get("wayland") == "0":
        argv.append("--no-wayland")
    if game.get("lang"):
        argv += ["--lang", game["lang"]]
    hook = (tr.get("hook_code") or "").strip()
    if hook:
        argv += ["--hook-code", hook]
    if setup:
        argv += ["--setup"]
        if tr.get("show_hooker") == "1":
            argv += ["--show-hooker"]
    return argv
