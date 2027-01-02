"""Build launch argv & environment for Proton, RPG Maker, Native, Gamescope, and Translation."""
from __future__ import annotations

import os
import shlex
import sys

from . import library, paths, system, upscale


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


# Per-game overlay toggles: game field -> MangoHud config keys (default on/off).
HUD_TOGGLES = (
    ("hud_fps", ("fps",), True),
    ("hud_frametime", ("frametime",), True),
    ("hud_graph", ("frame_timing",), True),
    ("hud_gpu", ("gpu_stats",), True),
    ("hud_cpu", ("cpu_stats",), True),
    ("hud_ram", ("ram",), False),
    ("hud_vram", ("vram",), False),
    ("hud_temp", ("gpu_temp", "cpu_temp"), False),
    ("hud_power", ("gpu_power", "cpu_power"), False),
)
HUD_POSITIONS = ("top-left", "top-right", "bottom-left", "bottom-right")


def _hud_enabled(value, default):
    """Game factory flag ("1"/"0", empty/unset) -> bool with a default."""
    if value is None or value == "":
        return default
    return str(value) not in ("0", "false", "False")


def hud_config(game):
    """MANGOHUD_CONFIG tokens for a game's overlay settings ('' when disabled)."""
    if game.get("hud") != "1":
        return ""
    parts = []
    for field, keys, default in HUD_TOGGLES:
        enabled = _hud_enabled(game.get(field), default)
        for key in keys:
            parts.append(key if enabled else f"{key}=0")

    position = (game.get("hud_position") or "top-left").strip()
    if position not in HUD_POSITIONS:
        position = "top-left"
    parts.append(f"position={position}")

    try:
        font_size = int(str(game.get("hud_font_size") or 24))
    except ValueError:
        font_size = 24
    parts.append(f"font_size={max(8, min(48, font_size))}")

    try:
        alpha = float(str(game.get("hud_bg_alpha") or 0.5))
    except ValueError:
        alpha = 0.5
    parts.append(f"background_alpha={max(0.0, min(1.0, alpha)):g}")

    extra = (game.get("hud_extra") or "").replace("\n", "").replace("\r", "").strip(" ,")
    if extra:
        parts.append(extra)
    return ",".join(parts)


def hud_args(game):
    """Runner argv fragment: `--hud [--hud-config OPTS]` when the overlay is on."""
    if game.get("hud") != "1":
        return []
    cfg = hud_config(game)
    return ["--hud"] + (["--hud-config", cfg] if cfg else [])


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


def extra_env(game, *, unfiltered=False):
    """Parsed per-game environment overrides, respecting A/B unfiltered precedence."""
    env = library.parse_launch_env(game.get("launch_env") or "")
    if unfiltered or filter_disabled(game):
        for var in paths.VKBASALT_ENV_VARS:
            env.pop(var, None)
        env.pop("DISABLE_VKBASALT", None)
    return env


def build_command(game, gid=None):
    """Argv for a library entry (mirrors the bash runners)."""
    runner = game["runner"]
    if runner not in paths.RUNNERS:
        raise ValueError(f"Unknown runner '{runner}' (expected proton, rpgmaker or native).")
    variant = game.get("variant", "L")
    fps = game.get("fps", "off")
    fps_method = (game.get("fps_method") or "auto").strip()
    present_mode = (game.get("present_mode") or "auto").strip()
    gpu = game.get("gpu", "auto (discrete GPU preferred)")
    pmode = game.get("prefix_mode", "shared")
    lang = game.get("lang", "")
    wow64 = game.get("wow64", "")
    wayland = game.get("wayland", "")
    renpy_renderer = (game.get("renpy_renderer") or "").strip()
    gl_mode = (game.get("gl_mode") or "zink").strip()
    proton = (game.get("proton") or "").strip()
    launch_args = library.parse_launch_args(game.get("launch_args") or "")
    path = game["path"]

    if runner == "proton":
        argv = [
            os.path.join(paths.SCRIPTS_DIR, "proton-migaki.sh"),
            "--variant", variant,
            "--fps", fps,
            "--prefix-mode", pmode if pmode in ("shared", "game") else "shared",
        ]
        if fps_method in ("dxvk", "late", "early"):
            argv += ["--fps-method", fps_method]
        if present_mode in ("fifo", "mailbox", "fifo_relaxed", "immediate"):
            argv += ["--present-mode", present_mode]
        if gid:
            argv += ["--gameid", library.sanitize_id(gid)]
        if proton:
            argv += ["--proton", proton]
        if wow64 == "0":
            argv.append("--no-wow64")
        elif wow64 == "1":
            argv.append("--wow64")
        if wayland == "1":
            argv.append("--wayland")
        elif wayland == "0":
            argv.append("--no-wayland")
        argv += hud_args(game)
        if lang:
            argv += ["--lang", lang]
        if renpy_renderer and renpy_renderer != "auto":
            argv += ["--renpy-renderer", renpy_renderer]
        dxvk_af = (game.get("dxvk_af") or "").strip()
        if dxvk_af in ("4", "8", "16"):
            argv += ["--dxvk-af", dxvk_af]
        if gpu and not gpu.startswith("auto"):
            argv += ["--dxvk-device", gpu]
        argv.append(path)
        if launch_args:
            argv.append("--")
            argv.extend(launch_args)
    elif runner == "rpgmaker":
        inner_gpu = gpu_icd(gpu)
        if inner_gpu == "auto" and game.get("upscale") == "1":
            resolved_pci = system.gpu_pci_id(gpu)
            inner_gpu = system.gpu_vendor_for_pci(resolved_pci) or "auto"
        argv = [
            os.path.join(paths.SCRIPTS_DIR, "rpgmaker-migaki.sh"),
            "--variant", variant,
            "--gpu", inner_gpu,
            "--fps", fps,
        ]
        if fps_method in ("late", "early"):
            argv += ["--fps-method", fps_method]
        if present_mode in ("fifo", "mailbox", "fifo_relaxed", "immediate"):
            argv += ["--present-mode", present_mode]
        argv += hud_args(game)
        argv += ["--gamepath", path]
    elif runner == "native":
        inner_gpu = gpu_icd(gpu)
        if inner_gpu == "auto" and game.get("upscale") == "1":
            resolved_pci = system.gpu_pci_id(gpu)
            inner_gpu = system.gpu_vendor_for_pci(resolved_pci) or "auto"
        argv = [
            os.path.join(paths.SCRIPTS_DIR, "native-migaki.sh"),
            "--variant", variant,
            "--gl", gl_mode if gl_mode in ("zink", "auto") else "zink",
            "--gpu", inner_gpu,
            "--fps", fps,
        ]
        if fps_method in ("late", "early"):
            argv += ["--fps-method", fps_method]
        if present_mode in ("fifo", "mailbox", "fifo_relaxed", "immediate"):
            argv += ["--present-mode", present_mode]
        argv += hud_args(game)
        if lang:
            argv += ["--lang", lang]
        argv.append(path)
        if launch_args:
            argv.append("--")
            argv.extend(launch_args)
    else:
        raise ValueError(f"Unknown runner '{runner}' (expected proton, rpgmaker or native).")

    return _with_upscale(game, gid, argv)


def _with_upscale(game, gid, argv):
    """Wrap a runner argv in `scripts/gamescope-migaki.sh` when upscale=1."""
    if game.get("upscale") != "1":
        return argv
    gs_bin = os.environ.get("MIGAKI_GAMESCOPE") or paths.GAMESCOPE_BIN
    if not os.access(gs_bin, os.X_OK):
        print(
            "warning: upscale requested but gamescope is not installed — launching without the upscaler",
            file=sys.stderr,
        )
        return argv
    if not gid:
        return argv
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
    # Optional per-game gamescope arguments, preserving shell quoting and
    # rejecting bare `--` separators.
    gs_args = (game.get("gamescope_args") or "").strip()
    if gs_args:
        try:
            tokens = shlex.split(gs_args)
        except ValueError:
            tokens = gs_args.split()
        clean_tokens = [tok for tok in tokens if tok and tok != "--"]
        if any(any(ch.isspace() for ch in tok) for tok in clean_tokens):
            for tok in clean_tokens:
                wrapper += ["--gs-arg", tok]
        elif clean_tokens:
            wrapper += ["--gs-args", " ".join(clean_tokens)]
    wrapper.append("--")
    return wrapper + argv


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
