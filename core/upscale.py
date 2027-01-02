"""Per-game upscale profile: the resolution a game really renders at, and what
the CuNNy 2x filter does with it.

Discovery has two layers, cheapest first:

  A. runtime (universal) — gamescope prints
     `MIGAKI_UPSCALE input=… cnn=… out=…` when the filter engages, and
     scripts/gamescope-migaki.sh feeds that line to `upscale-note`.
  B. engine config (where a readable source exists) — RPG Maker MV/MZ via
     SRD_GameUpgrade's "Game Resolution" or `package.json`'s `window`.

The verdict compares the network's output (input x2, fixed by the model) with
the presented resolution: `exact` when 2x lands on it, `downscale` when the
network overshoots, `upscale` when the compositor stretches after the network,
and `disabled` when the filter never engaged because the game already fills the
output on its own.
"""
from __future__ import annotations

import datetime
import glob
import json
import os
import re
import socket
import subprocess
import time

from . import paths, store, system

_MONITOR_CACHE: tuple[float, tuple[int, int]] | None = None
_MONITOR_CACHE_TTL = 5.0

VERDICTS = ("exact", "downscale", "upscale", "supersample", "disabled")
DEFAULT_MONITOR = (1920, 1080)

# What the packaged gamescope can run (`-F`). `cunny` stays the default (4x16-NVL).
FILTERS = (
    ("cunny-4x12", "CuNNy 4x12-NVL (Light)"),
    ("cunny", "CuNNy 4x16-NVL (Balanced)"),
    ("cunny-4x24", "CuNNy 4x24-NVL (Sharp)"),
    ("cunny-8x32", "CuNNy 8x32-NVL (Ultra)"),
    ("fsrcnnx-8", "FSRCNNX 8-0-4-1 (Balanced 3D)"),
    ("fsrcnnx-16", "FSRCNNX 16-0-4-1 (Sharp 3D)"),
    ("anime4k-3d", "Anime4K 3D US (Fast)"),
    ("anime4k-3d-aa", "Anime4K 3D AA US (Anti-Aliasing)"),
    ("artcnn-c4f16", "ArtCNN C4F16 (Balanced)"),
    ("artcnn-c4f16-ds", "ArtCNN C4F16 DS (Denoise + Sharp)"),
    ("artcnn-c4f32-ds", "ArtCNN C4F32 DS (Ultra)"),
    ("anime4k", "Anime4K CNN UL"),
    ("fsr", "AMD FSR 1.0"),
    ("nis", "NVIDIA Image Scaling"),
    ("pixel", "Pixel (Integer)"),
    ("linear", "Bilinear"),
    ("nearest", "Nearest Neighbor"),
)
FILTER_FAMILIES = {
    "cunny-4x12": "cunny",
    "cunny": "cunny",
    "cunny-4x24": "cunny",
    "cunny-8x32": "cunny",
    "fsrcnnx-8": "fsrcnnx",
    "fsrcnnx-16": "fsrcnnx",
    "anime4k-3d": "anime4k_3d",
    "anime4k-3d-aa": "anime4k_3d",
    "artcnn-c4f16": "artcnn",
    "artcnn-c4f16-ds": "artcnn",
    "artcnn-c4f32-ds": "artcnn",
    "anime4k": "anime4k",
    "fsr": "spatial",
    "nis": "spatial",
    "pixel": "classic",
    "linear": "classic",
    "nearest": "classic",
}
FILTER_TAGS = {
    "cunny-4x12": "CuNNy",
    "cunny": "CuNNy",
    "cunny-4x24": "CuNNy",
    "cunny-8x32": "CuNNy",
    "fsrcnnx-8": "FSRCNNX",
    "fsrcnnx-16": "FSRCNNX",
    "anime4k-3d": "Anime4K 3D",
    "anime4k-3d-aa": "Anime4K 3D",
    "artcnn-c4f16": "ArtCNN",
    "artcnn-c4f16-ds": "ArtCNN",
    "artcnn-c4f32-ds": "ArtCNN",
    "anime4k": "Anime4K",
    "fsr": "FSR",
    "nis": "NIS",
    "pixel": "Pixel",
    "linear": "Bilinear",
    "nearest": "Nearest",
}
NEURAL_2X_FILTERS = frozenset({
    "cunny-4x12", "cunny", "cunny-4x24", "cunny-8x32",
    "fsrcnnx-8", "fsrcnnx-16",
    "anime4k-3d", "anime4k-3d-aa",
    "artcnn-c4f16", "artcnn-c4f16-ds", "artcnn-c4f32-ds",
    "anime4k",
})
FILTER_NAMES = tuple(name for name, _ in FILTERS)
FILTER_LABELS = dict(FILTERS)
DEFAULT_FILTER = "cunny"


def filter_metadata():
    """Canonical structured list of upscaler metadata for GUI and CLI."""
    return [
        {
            "value": v,
            "label": lbl,
            "family": FILTER_FAMILIES.get(v, "other"),
            "tag": FILTER_TAGS.get(v, v.upper()),
            "neural2x": v in NEURAL_2X_FILTERS,
        }
        for v, lbl in FILTERS
    ]


def normalize_filter(name):
    """A selectable upscaler name, falling back to the default."""
    candidate = (name or "").strip().lower()
    if candidate == "cunny-4x16":
        return DEFAULT_FILTER
    return candidate if candidate in FILTER_LABELS else DEFAULT_FILTER


def filter_for(gid):
    """The upscaler stored for a game (`cunny` when none was chosen)."""
    return normalize_filter((load().get(gid) or {}).get("filter"))


def load():
    """The stored profiles, keyed by game id."""
    doc = store.load_json(paths.UPSCALE_JSON, {"games": {}}, strict=True)
    if not isinstance(doc, dict):
        raise store.StoreError(f"{paths.UPSCALE_JSON}: top-level JSON value must be an object")
    games = doc.get("games", {})
    return games if isinstance(games, dict) else {}


def save(games):
    store.save_json(paths.UPSCALE_JSON, {"games": games})


def _size(text):
    """"WxH" -> (w, h); None when it is not a positive size."""
    try:
        w, h = str(text or "").strip().lower().split("x", 1)
        w, h = int(w), int(h)
    except (ValueError, AttributeError):
        return None
    return (w, h) if w > 0 and h > 0 else None


def _hyprland_monitors():
    """Query Hyprland monitors JSON via UNIX socket (0.2ms, zero fork), fallback to hyprctl."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    if not sig:
        return None
    xdg = os.environ.get("XDG_RUNTIME_DIR", "")
    if xdg:
        sock_path = os.path.join(xdg, "hypr", sig, ".socket.sock")
        if os.path.exists(sock_path):
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(1.5)
                    s.connect(sock_path)
                    s.sendall(b"j/monitors")
                    chunks = []
                    while True:
                        buf = s.recv(65536)
                        if not buf:
                            break
                        chunks.append(buf)
                monitors = json.loads(b"".join(chunks).decode("utf-8", errors="replace"))
                if isinstance(monitors, list):
                    return monitors
            except (OSError, ValueError):
                pass
    try:
        raw = subprocess.run(
            ["hyprctl", "monitors", "-j"],
            capture_output=True, text=True, timeout=5,
        ).stdout
        monitors = json.loads(raw)
        return monitors if isinstance(monitors, list) else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _monitor_from_hyprctl():
    monitors = _hyprland_monitors()
    if not monitors:
        return None
    for focused_only in (True, False):
        for mon in monitors:
            if not isinstance(mon, dict):
                continue
            if focused_only and not mon.get("focused"):
                continue
            size = _size(f"{mon.get('width')}x{mon.get('height')}")
            if size:
                return size
    return None


def _monitor_from_xrandr():
    if not os.environ.get("DISPLAY"):
        return None
    try:
        out = subprocess.run(
            ["xrandr", "--current"], capture_output=True, text=True, timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    # Prefer primary connected output, else first active mode line (marked with *).
    primary = re.search(r"connected\s+primary\s+(\d+x\d+)\+", out)
    if primary:
        size = _size(primary.group(1))
        if size:
            return size
    for line in out.splitlines():
        if "*" in line:
            m = re.search(r"(\d+x\d+)", line)
            if m:
                size = _size(m.group(1))
                if size:
                    return size
    return None


def _monitor_from_drm():
    for d in sorted(glob.glob("/sys/class/drm/card*-*")):
        try:
            with open(os.path.join(d, "status"), encoding="utf-8") as f:
                if f.read().strip() != "connected":
                    continue
            en = os.path.join(d, "enabled")
            if os.path.isfile(en):
                with open(en, encoding="utf-8") as f:
                    if f.read().strip() != "enabled":
                        continue
            with open(os.path.join(d, "modes"), encoding="utf-8") as f:
                first = f.readline().strip()
            size = _size(first)
            if size:
                return size
        except OSError:
            continue
    return None


def monitor_size():
    """Focused monitor `(width, height)`: Hyprland -> xrandr -> DRM sysfs -> 1920x1080."""
    global _MONITOR_CACHE
    now = time.monotonic()
    if _MONITOR_CACHE is not None and (now - _MONITOR_CACHE[0]) < _MONITOR_CACHE_TTL:
        return _MONITOR_CACHE[1]
    res = (
        _monitor_from_hyprctl()
        or _monitor_from_xrandr()
        or _monitor_from_drm()
        or DEFAULT_MONITOR
    )
    _MONITOR_CACHE = (now, res)
    return res


def _refresh_from_drm() -> int:
    for d in sorted(glob.glob("/sys/class/drm/card*-*")):
        try:
            with open(os.path.join(d, "status"), encoding="utf-8") as f:
                if f.read().strip() != "connected":
                    continue
            en = os.path.join(d, "enabled")
            if os.path.isfile(en):
                with open(en, encoding="utf-8") as f:
                    if f.read().strip() != "enabled":
                        continue
            # Check CRTC mode if exposed by sysfs, otherwise skip (DRM modes omits Hz).
            for cand in ("mode", "modes"):
                p = os.path.join(d, cand)
                if not os.path.isfile(p):
                    continue
                with open(p, encoding="utf-8") as f:
                    line = f.readline().strip()
                m = re.search(r"@(\d+(?:\.\d+)?)", line)
                if m:
                    hz = int(round(float(m.group(1))))
                    if hz >= 30:
                        return hz
        except (OSError, ValueError):
            continue
    return 0


def _refresh_from_xrandr() -> int:
    if not os.environ.get("DISPLAY") or not shutil.which("xrandr"):
        return 0
    try:
        out = subprocess.check_output(
            ["xrandr", "--current"], stderr=subprocess.DEVNULL, text=True, timeout=2
        )
    except (OSError, subprocess.SubprocessError):
        return 0
    fallback = 0
    for line in out.splitlines():
        if "*" not in line:
            continue
        m = re.search(r"(\d+(?:\.\d+)?)\*", line)
        if not m:
            continue
        hz = int(round(float(m.group(1))))
        if hz >= 30:
            if "primary" in line:
                return hz
            if not fallback:
                fallback = hz
    return fallback


def monitor_refresh() -> int:
    """Focused monitor refresh rate in Hz (rounded int), or 0 when unavailable."""
    monitors = _hyprland_monitors()
    if monitors:
        for focused_only in (True, False):
            for mon in monitors:
                if not isinstance(mon, dict):
                    continue
                if focused_only and not mon.get("focused"):
                    continue
                try:
                    hz = int(round(float(mon.get("refreshRate", 0))))
                except (TypeError, ValueError):
                    hz = 0
                if hz >= 30:
                    return hz
    return _refresh_from_drm() or _refresh_from_xrandr()


def default_render(mon=None):
    """Default upscale base: half monitor when >= 720p, else 2/3 (e.g. 1280x720 on 1080p)."""
    w, h = mon or monitor_size()
    if h // 2 >= 720:
        return f"{w // 2}x{h // 2}"
    rw = int(round(w * 2 / 3 / 2)) * 2
    rh = int(round(h * 2 / 3 / 2)) * 2
    return f"{rw}x{rh}"


def engine_base(path, runner=""):
    """Resolution the engine itself is configured for ('816x624', '1280x720'), or ''.

    Inspects RPG Maker MV/MZ (`System.json`, `plugins.js`, `package.json`),
    Ren'Py (`game/gui.rpy`, `game/options.rpy`), and KiriKiri (`Config.tjs`)
    regardless of which runner was picked.
    """
    if not path:
        return ""
    root = path if os.path.isdir(path) else os.path.dirname(path)
    if not os.path.isdir(root):
        return ""

    # 1. RPG Maker MZ / MV (plugins override System.json / package.json)
    search_dirs: list[str] = []
    seen_dirs: set[str] = set()
    try:
        from . import detect as _detect
        wr = _detect.find_rpgmaker_web_root(root)
        if wr is not None:
            real_wr = os.path.realpath(wr[0])
            seen_dirs.add(real_wr)
            search_dirs.append(wr[0])
    except Exception:
        pass
    for sub in (os.path.join(root, "www"), root):
        real_sub = os.path.realpath(sub)
        if real_sub not in seen_dirs:
            seen_dirs.add(real_sub)
            search_dirs.append(sub)
    for d in search_dirs:
        found = _plugins_resolution(os.path.join(d, "js", "plugins.js"))
        if found:
            return found
    for d in search_dirs:
        found = _rpgmaker_system_resolution(os.path.join(d, "data", "System.json"))
        if found:
            return found
    for d in search_dirs:
        found = _package_resolution(os.path.join(d, "package.json"))
        if found:
            return found

    # 2. Ren'Py (gui.init(W, H) or config.screen_width/height)
    game_dir = os.path.join(root, "game") if os.path.isdir(os.path.join(root, "game")) else root
    found = _renpy_resolution(game_dir)
    if found:
        return found

    # 3. KiriKiri (Config.tjs)
    found = _kirikiri_resolution(root)
    if found:
        return found

    return ""


def _plugins_resolution(file):
    try:
        with open(file, encoding="utf-8-sig", errors="replace") as f:
            raw = f.read()
        plugins = json.loads(raw[raw.index("["):].rstrip().rstrip(";"))
    except (OSError, ValueError):
        return ""
    if not isinstance(plugins, list):
        return ""
    for plugin in plugins:
        if not isinstance(plugin, dict) or not plugin.get("status", True):
            continue
        name = str(plugin.get("name") or "")
        params = plugin.get("parameters") or {}
        if name == "SRD_GameUpgrade":
            for key in ("Game Resolution", "Screen Resolution"):
                value = params.get(key)
                if isinstance(value, str) and value.strip():
                    try:
                        value = json.loads(value)
                    except ValueError:
                        continue
                if not isinstance(value, dict):
                    continue
                size = _size(f"{value.get('Width')}x{value.get('Height')}")
                if size:
                    return f"{size[0]}x{size[1]}"
        elif name in ("Community_Basic", "YEP_CoreEngine"):
            w = params.get("screenWidth") or params.get("Screen Width")
            h = params.get("screenHeight") or params.get("Screen Height")
            size = _size(f"{w}x{h}")
            if size:
                return f"{size[0]}x{size[1]}"
    return ""


def _rpgmaker_system_resolution(file):
    try:
        with open(file, encoding="utf-8-sig", errors="replace") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return ""
    adv = data.get("advanced") if isinstance(data, dict) else None
    if not isinstance(adv, dict):
        return ""
    size = _size(f"{adv.get('screenWidth')}x{adv.get('screenHeight')}")
    return f"{size[0]}x{size[1]}" if size else ""


def _renpy_resolution(game_dir):
    gui_rpy = os.path.join(game_dir, "gui.rpy")
    try:
        with open(gui_rpy, encoding="utf-8-sig", errors="replace") as f:
            text = f.read(32768)
        m = re.search(r"gui\.init\s*\(\s*(\d+)\s*,\s*(\d+)", text)
        if m:
            size = _size(f"{m.group(1)}x{m.group(2)}")
            if size:
                return f"{size[0]}x{size[1]}"
    except OSError:
        pass
    opt_rpy = os.path.join(game_dir, "options.rpy")
    try:
        with open(opt_rpy, encoding="utf-8-sig", errors="replace") as f:
            text = f.read(32768)
        mw = re.search(r"config\.screen_width\s*=\s*(\d+)", text)
        mh = re.search(r"config\.screen_height\s*=\s*(\d+)", text)
        if mw and mh:
            size = _size(f"{mw.group(1)}x{mh.group(1)}")
            if size:
                return f"{size[0]}x{size[1]}"
    except OSError:
        pass
    return ""


def _kirikiri_resolution(root):
    for sub in ("", "system", "data/system"):
        cfg = os.path.join(root, sub, "Config.tjs")
        if not os.path.isfile(cfg):
            continue
        try:
            with open(cfg, encoding="cp932", errors="replace") as f:
                text = f.read(32768)
            mw = re.search(r";\s*scWidth\s*=\s*(\d+)", text)
            mh = re.search(r";\s*scHeight\s*=\s*(\d+)", text)
            if mw and mh:
                size = _size(f"{mw.group(1)}x{mh.group(1)}")
                if size:
                    return f"{size[0]}x{size[1]}"
        except OSError:
            continue
    return ""


def _package_resolution(file):
    try:
        with open(file, encoding="utf-8-sig", errors="replace") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return ""
    window = data.get("window") if isinstance(data, dict) else None
    if not isinstance(window, dict):
        return ""
    size = _size(f"{window.get('width')}x{window.get('height')}")
    return f"{size[0]}x{size[1]}" if size else ""


def profile(gid):
    """The full profile for a game, with `render`/`output` resolved dynamically."""
    game = store.load_games().get(gid) or {}
    saved = load().get(gid) or {}
    path = game.get("path", "")
    runner = game.get("runner", "")
    mon = monitor_size()
    detected = system.detect(path) if path else None
    base = engine_base(path, runner)
    base_sz = _size(base)
    render_set = bool(saved.get("render_set")) and bool(_size(saved.get("render")))
    if render_set:
        render = saved["render"]
        render_source = "manual"
    elif base_sz and (base_sz[0] < mon[0] or base_sz[1] < mon[1]):
        render = base
        render_source = "engine"
    else:
        render = default_render(mon)
        render_source = "auto"
    return {
        "render": render,
        "render_set": render_set,
        "render_source": render_source,
        "output": f"{mon[0]}x{mon[1]}",
        "filter": normalize_filter(saved.get("filter")),
        "observed_input": saved.get("observed_input", ""),
        "observed_cnn": saved.get("observed_cnn", ""),
        "verdict": saved.get("verdict", "disabled"),
        "scale": saved.get("scale", 0.0),
        "engine": (detected[0] if detected else "") or saved.get("engine", ""),
        "engine_base": base,
        "updated": saved.get("updated", ""),
        "gamescope_installed": os.access(paths.GAMESCOPE_BIN, os.X_OK),
    }


MIN_OBSERVED_DIM = 64


def _is_dummy_size(value):
    sz = _size(value)
    return bool(sz and (sz[0] < MIN_OBSERVED_DIM or sz[1] < MIN_OBSERVED_DIM))


def recommend(prof, mon=None):
    """Return `{verdict, scale, cnn, note}` for an upscale profile."""
    mon = mon or monitor_size()
    mon_size = f"{mon[0]}x{mon[1]}"
    raw_input = prof.get("observed_input")
    is_dummy = _is_dummy_size(raw_input)
    inp = None if is_dummy else _size(raw_input)
    cnn = None if is_dummy else _size(prof.get("observed_cnn"))
    render = prof.get("render") or default_render(mon)
    render_size = _size(render)
    flt = normalize_filter(prof.get("filter"))
    is_ss = bool(render_size and (render_size[0] > mon[0] or render_size[1] > mon[1]))
    if is_ss and flt not in NEURAL_2X_FILTERS and not inp:
        ss = max(render_size[0] / mon[0], render_size[1] / mon[1])
        return {
            "verdict": "supersample",
            "scale": round(ss, 4),
            "cnn": "",
            "reason_code": "supersampling",
            "reason_args": {"render": render, "output": mon_size, "scale": f"{ss:.2f}"},
            "note": f"supersampling {render} -> {mon_size} ({ss:.2f}x 3D downsampling)",
        }
    reason_code = ""
    reason_args = {}
    if inp and cnn:
        ratios = (cnn[0] / mon[0], cnn[1] / mon[1])
        if cnn == mon:
            verdict, scale = "exact", 1.0
            reason_code = "exact"
            reason_args = {"output": mon_size}
            note = f"2x lands exactly on {mon_size}"
        elif max(ratios) > 1:
            verdict, scale = "downscale", max(ratios)
            reason_code = "downscale"
            reason_args = {"cnn": f"{cnn[0]}x{cnn[1]}", "output": mon_size, "input": f"{inp[0]}x{inp[1]}"}
            note = f"2x supersampling ({cnn[0]}x{cnn[1]} -> {mon_size}) from {inp[0]}x{inp[1]}"
        else:
            verdict, scale = "upscale", min(ratios)
            reason_code = "upscale"
            reason_args = {"stretch": f"{1 / scale:.2f}"}
            note = f"stretching {1 / scale:.2f}x after the network"
    else:
        verdict, scale = "disabled", 0.0
        if inp or is_dummy or not prof.get("updated"):
            reason_code = "not_measured"
            note = "not measured yet: launch once with 2x upscale enabled"
        else:
            reason_code = "never_engaged"
            reason_args = {"output": mon_size, "suggested": default_render(mon)}
            note = (
                f"the filter never engaged: the game already fills {mon_size} on its own; "
                f"lower the in-game resolution to {default_render(mon)} to use it"
            )

    hints = []
    if prof.get("observed_input") == render:
        hints.append(f"base pinned to virtual mode {render}: change render size to move it")
    base = _size(prof.get("engine_base"))
    if is_ss and flt in NEURAL_2X_FILTERS:
        hints.append(
            f"render {render} is above {mon_size} with a 2x neural filter ({flt}): "
            "switch filter to Bilinear (linear) for 3D supersampling"
        )
    if base and render_size and (render_size[0] < base[0] or render_size[1] < base[1]):
        hints.append(
            f"render {render} is below the engine's own resolution ({base[0]}x{base[1]}): "
            "the game cannot use it"
        )
    if hints:
        note = f"{note} — {'; '.join(hints)}"
    return {
        "verdict": verdict,
        "scale": round(scale, 4),
        "cnn": prof.get("observed_cnn", ""),
        "reason_code": reason_code,
        "reason_args": reason_args,
        "note": note,
    }


def note(gid, input=None, cnn=None, out=None, render=None, output=None):
    """Record what a run observed and return the new recommendation."""
    prof = profile(gid)
    if input is not None and _is_dummy_size(input):
        if render is None and output is None:
            return recommend(prof)
        input = None
        cnn = None
        out = None
    entry = load().get(gid) or {}
    if input is None and cnn is None and out is None and render is None and output is None:
        entry["observed_input"] = ""
        entry["observed_cnn"] = ""
    if input is not None:
        entry["observed_input"] = input
    if cnn is not None:
        entry["observed_cnn"] = cnn
    if out is not None:
        entry["output"] = out
    if render is not None:
        entry["render"] = render
        entry["render_set"] = True
    if output is not None:
        entry["output"] = output
    entry["filter"] = prof["filter"]
    entry["engine"] = prof["engine"]
    entry.setdefault("render", prof["render"])
    entry.setdefault("output", prof["output"])
    entry["updated"] = _now()
    rec = recommend(dict(prof, **entry))
    entry["verdict"] = rec["verdict"]
    entry["scale"] = rec["scale"]
    def _apply(doc):
        if not isinstance(doc, dict):
            raise store.StoreError(f"{paths.UPSCALE_JSON}: top-level JSON value must be an object")
        games = doc.get("games")
        if not isinstance(games, dict):
            games = doc["games"] = {}
        games[gid] = entry

    store.mutate_json(paths.UPSCALE_JSON, _apply, {"games": {}})
    return rec


def set_filter(gid, value):
    """Persist the upscaler for a game."""
    name = normalize_filter(value)
    holder = {}

    def _apply(doc):
        if not isinstance(doc, dict):
            raise store.StoreError(f"{paths.UPSCALE_JSON}: top-level JSON value must be an object")
        games = doc.get("games")
        if not isinstance(games, dict):
            games = doc["games"] = {}
        entry = dict(games.get(gid) or {})
        if name == DEFAULT_FILTER:
            entry.pop("filter", None)
        else:
            entry["filter"] = name
        if entry:
            games[gid] = entry
        else:
            games.pop(gid, None)
        holder["entry"] = entry

    store.mutate_json(paths.UPSCALE_JSON, _apply, {"games": {}})
    return holder["entry"]


def set_render(gid, value):
    """Persist ('WxH') or clear ('') the explicit render override."""
    holder = {}

    def _apply(doc):
        if not isinstance(doc, dict):
            raise store.StoreError(f"{paths.UPSCALE_JSON}: top-level JSON value must be an object")
        games = doc.get("games")
        if not isinstance(games, dict):
            games = doc["games"] = {}
        entry = dict(games.get(gid) or {})
        if value:
            entry["render"] = value
            entry["render_set"] = True
            entry["updated"] = _now()
        else:
            entry.pop("render", None)
            entry.pop("render_set", None)
        if entry:
            games[gid] = entry
        else:
            games.pop(gid, None)
        holder["entry"] = entry

    store.mutate_json(paths.UPSCALE_JSON, _apply, {"games": {}})
    return holder["entry"]


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
