"""System probes: shaders, GPUs, Vulkan PCI IDs, Proton builds, locales, and engine detection."""
from __future__ import annotations

import glob
import json
import os
import re
import subprocess
import time

from . import detect as detect_mod
from . import paths

# GPU list cache lifetime. Hardware changes are caught by gpu_fingerprint();
# the TTL only covers driver/name changes without a hardware change.
GPU_CACHE_TTL = 24 * 3600

_PCI_VENDOR_NAMES = {
    "0x10de": "nvidia",
    "0x1002": "amd",
    "0x8086": "intel",
}


def _load_presets_data() -> dict:
    try:
        with open(paths.PRESETS_JSON, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def list_presets():
    """Clear-preset names from shaders/presets.json, preferred order first."""
    data = _load_presets_data()
    if not data:
        return []
    order = ["Clear_Restore", "Clear_Restore_AA", "Clear_Restore_Vivid"]
    return [n for n in order if n in data] + [n for n in data if n not in order]


def preset_note(name):
    """The manifest `note` for a preset, or ''."""
    entry = _load_presets_data().get(name)
    if isinstance(entry, dict):
        return str(entry.get("note", ""))
    return ""


def variant_note(name):
    """Human note: manifest note for presets, static note for Restore."""
    return preset_note(name) or paths.VARIANT_NOTES.get(name, "")


def list_variants():
    """Filter names for the GUI/TUI: Restore shaders first, then Clear presets."""
    found = []
    try:
        for fn in sorted(os.listdir(paths.SHADERS_DIR)):
            m = re.fullmatch(r"Anime4K_Restore_(.+)\.fx", fn)
            if m:
                found.append(m.group(1))
    except OSError:
        pass
    order = ["S", "M", "L", "VL", "UL", "Soft_S", "Soft_M", "Soft_L", "Soft_VL", "Soft_UL"]
    restore = [v for v in order if v in found] + [v for v in found if v not in order]
    return restore + [p for p in list_presets() if p not in restore]


def variant_catalog():
    """Structured variant list matching installed `.fx` files and `presets.json`."""
    presets_data = _load_presets_data()
    preset_names = set(presets_data.keys())
    variants = list_variants()
    known = {entry["id"]: dict(entry) for entry in paths.VARIANT_CATALOG}
    out = []
    for vid in variants:
        preset_entry = presets_data.get(vid)
        p_note = str(preset_entry.get("note", "")) if isinstance(preset_entry, dict) else ""
        note = p_note or paths.VARIANT_NOTES.get(vid, "")
        item = known.get(vid)
        if item is None:
            is_preset = vid in preset_names
            item = {
                "id": vid,
                "family": "clear" if is_preset else ("soft" if vid.startswith("Soft_") else "cnn"),
                "badge": "3D" if is_preset else ("SOFT" if vid.startswith("Soft_") else "CNN"),
                "tier": vid,
                "res": "",
                "cost": 2,
                "note": note,
            }
        else:
            item["note"] = note or item.get("note", "")
        out.append(item)
    return out


def list_gpu_details():
    """Parse Vulkan physical devices from `vulkaninfo --summary`.

    Returns list of `{name, vendor_id, device_id, pci_id, type}`.
    """
    try:
        out = subprocess.run(
            ["vulkaninfo", "--summary"],
            capture_output=True, text=True, timeout=15,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []

    gpus = []
    cur: dict[str, str] = {}
    for line in out.splitlines():
        s = line.strip()
        if re.match(r"^(GPU\d+:|GPU id)", s):
            if cur.get("name"):
                gpus.append(cur)
            cur = {}
        elif s.startswith("vendorID"):
            m = re.search(r"0x([0-9a-fA-F]+)", s)
            if m:
                cur["vendor_id"] = m.group(1).lower().zfill(4)
        elif s.startswith("deviceID"):
            m = re.search(r"0x([0-9a-fA-F]+)", s)
            if m:
                cur["device_id"] = m.group(1).lower().zfill(4)
        elif s.startswith("deviceType"):
            cur["type"] = s.split("=", 1)[1].strip().split("PHYSICAL_DEVICE_TYPE_")[-1]
        elif s.startswith("deviceName"):
            if "name" in cur:
                gpus.append(cur)
                cur = {}
            cur["name"] = s.split("=", 1)[1].strip()
    if cur.get("name"):
        gpus.append(cur)

    deduped = []
    seen = set()
    for g in gpus:
        name = g.get("name", "")
        if not name or name in seen:
            continue
        seen.add(name)
        vid = g.get("vendor_id", "")
        did = g.get("device_id", "")
        g["pci_id"] = f"{vid}:{did}" if (vid and did) else ""
        deduped.append(g)
    return deduped


def list_gpus():
    """Display names from the Vulkan loader; first entry is auto."""
    names = ["auto (discrete GPU preferred)"]
    for g in list_gpu_details():
        names.append(g["name"])
    return names


def _drm_pci_entries() -> list[tuple[str, str, int]]:
    """Read `(vendor_name, vendor:device, boot_vga)` from DRM sysfs (zero GPU wake).

    `boot_vga` is `0` for discrete/non-boot GPUs, `1` for boot/integrated GPUs,
    and `-1` when the kernel attribute is unavailable.
    """
    entries: list[tuple[str, str, int]] = []
    for d in sorted(glob.glob("/sys/class/drm/card*/device")):
        try:
            with open(os.path.join(d, "vendor"), encoding="utf-8") as f:
                v_raw = f.read().strip().lower()
            with open(os.path.join(d, "device"), encoding="utf-8") as f:
                dev_raw = f.read().strip().lower()
        except OSError:
            continue
        boot_vga = -1
        bv_path = os.path.join(d, "boot_vga")
        if os.path.isfile(bv_path):
            try:
                with open(bv_path, encoding="utf-8") as f:
                    boot_vga = int(f.read().strip())
            except (OSError, ValueError):
                boot_vga = -1
        vname = _PCI_VENDOR_NAMES.get(v_raw, "")
        vid = v_raw.removeprefix("0x").zfill(4)
        did = dev_raw.removeprefix("0x").zfill(4)
        if vname and vid and did:
            entries.append((vname, f"{vid}:{did}", boot_vga))
    return entries


def _drm_pci_ids_by_vendor() -> dict[str, list[str]]:
    """Read `vendor:device` hex pairs from DRM sysfs (never wakes sleeping GPUs)."""
    by_vendor: dict[str, list[str]] = {}
    for vname, pci_id, _boot_vga in _drm_pci_entries():
        by_vendor.setdefault(vname, []).append(pci_id)
    return by_vendor


def gpu_vendor_for_pci(pci_id: str) -> str:
    """Return `'nvidia' | 'amd' | 'intel' | ''` for a `vendor:device` PCI hex pair."""
    if not pci_id or ":" not in pci_id:
        return ""
    vid = "0x" + pci_id.split(":", 1)[0].strip().lower().removeprefix("0x").zfill(4)
    return _PCI_VENDOR_NAMES.get(vid, "")


def gpu_pci_id(gpu_name: str) -> str:
    """Resolve a Vulkan device display name (or `'auto...'`) to `vendor:device` hex.

    When `gpu_name` is empty or starts with `'auto'`, picks the discrete GPU
    (`DISCRETE_GPU` in cached details, or `boot_vga == 0` via DRM sysfs — NVIDIA
    preferred on tie — then the active output GPU) so gamescope runs CuNNy on
    the dGPU instead of defaulting to an iGPU. Never wakes sleeping GPUs.
    """
    is_auto = not gpu_name or gpu_name.startswith("auto")
    try:
        with open(paths.GPU_CACHE, encoding="utf-8") as f:
            cached = json.load(f)
        cached_details = cached.get("details") or []
        cached_fp = cached.get("fingerprint") or ""
    except (OSError, ValueError, TypeError):
        cached_details = []
        cached_fp = ""

    if is_auto:
        # Prefer a discrete GPU from cached Vulkan details (NVIDIA first).
        disc = [g for g in cached_details if g.get("type") == "DISCRETE_GPU" and g.get("pci_id")]
        if disc:
            nv = [g for g in disc if "nvidia" in g.get("name", "").lower()]
            return (nv or disc)[0]["pci_id"]
        # Fall back to DRM sysfs without waking GPUs: boot_vga == 0 (discrete)
        # across all vendors (NVIDIA first on tie), then active display GPU.
        entries = _drm_pci_entries()
        drm_disc = [(v, pid) for v, pid, bv in entries if bv == 0]
        if drm_disc:
            nv_disc = [pid for v, pid in drm_disc if v == "nvidia"]
            return (nv_disc or [pid for _, pid in drm_disc])[0]
        by_vendor: dict[str, list[str]] = {}
        for v, pid, _bv in entries:
            by_vendor.setdefault(v, []).append(pid)
        if by_vendor.get("nvidia"):
            return by_vendor["nvidia"][0]
        if sum(len(v) for v in by_vendor.values()) > 1:
            for v in connector_gpu_vendors():
                if by_vendor.get(v):
                    return by_vendor[v][0]
        return ""

    for g in cached_details:
        name = g.get("name", "")
        if (name == gpu_name or gpu_name in name) and g.get("pci_id"):
            return g["pci_id"]

    low = gpu_name.lower()
    want_vendor = (
        "nvidia" if "nvidia" in low
        else ("amd" if any(k in low for k in ("amd", "radeon", "ati"))
              else ("intel" if "intel" in low else ""))
    )
    if want_vendor:
        drm_ids = _drm_pci_ids_by_vendor().get(want_vendor, [])
        if len(drm_ids) == 1:
            return drm_ids[0]

    # Never re-probe vulkaninfo if cache already has details for the current
    # hardware fingerprint (avoids waking a suspended dGPU on stale GPU names).
    cur_fp = gpu_fingerprint()
    if cached_details and cached_fp == cur_fp:
        return ""

    details = list_gpu_details()
    if details:
        gpus = ["auto (discrete GPU preferred)"] + [g["name"] for g in details]
        save_gpu_cache(gpus, cur_fp, details=details)
    for g in details:
        if g["name"] == gpu_name or gpu_name in g["name"]:
            if g.get("pci_id"):
                return g["pci_id"]
    return ""


def display_gpu_vendor():
    """Vendor of the GPU owning the X11/XWayland GLX session ('nvidia'|'amd'|'intel'|'')."""
    try:
        out = subprocess.run(
            ["glxinfo", "-B"], capture_output=True, text=True, timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in out.splitlines():
        if line.startswith("OpenGL renderer string:"):
            r = line.split(":", 1)[1]
            if "NVIDIA" in r:
                return "nvidia"
            if any(k in r for k in ("AMD", "Radeon", "ATI")):
                return "amd"
            if "Intel" in r:
                return "intel"
            return ""
    return ""


def connector_gpu_vendors():
    """Sorted unique vendors of GPUs driving a connected and enabled DRM output."""
    vendors = set()
    for d in sorted(glob.glob("/sys/class/drm/card*-*")):
        st_path = os.path.join(d, "status")
        if not os.path.isfile(st_path):
            continue
        try:
            with open(st_path, encoding="utf-8") as f:
                if f.read().strip() != "connected":
                    continue
            en_path = os.path.join(d, "enabled")
            if os.path.isfile(en_path):
                with open(en_path, encoding="utf-8") as f:
                    if f.read().strip() != "enabled":
                        continue
            card = os.path.basename(d).split("-", 1)[0]
            with open(f"/sys/class/drm/{card}/device/vendor", encoding="utf-8") as f:
                v = _PCI_VENDOR_NAMES.get(f.read().strip().lower(), "")
            if v:
                vendors.add(v)
        except OSError:
            continue
    return sorted(vendors)


def output_gpu_vendor():
    """Preferred vendor for an 'auto' GPU pick (pure Python, no bash round-trip)."""
    vs = connector_gpu_vendors()
    glx = display_gpu_vendor()
    if not vs:
        return glx
    if glx and glx in vs:
        return glx
    return vs[0]


def present_gpu_vendors():
    """All GPU vendors that can legitimately present a window."""
    vs = set(connector_gpu_vendors())
    glx = display_gpu_vendor()
    if glx:
        vs.add(glx)
    return sorted(vs)


def gpu_fingerprint():
    """Cheap hardware fingerprint (vendor:device per DRM card) for cache invalidation."""
    ids = []
    for d in sorted(glob.glob("/sys/class/drm/card*/device")):
        try:
            with open(os.path.join(d, "vendor"), encoding="utf-8") as f:
                vendor = f.read().strip().lower()
            with open(os.path.join(d, "device"), encoding="utf-8") as f:
                device = f.read().strip().lower()
        except OSError:
            continue
        if vendor and device:
            ids.append(f"{vendor}:{device}")
    if ids:
        return "|".join(ids)
    try:
        out = subprocess.run(
            ["lspci", "-nn"], capture_output=True, text=True, timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in out.splitlines():
        if not re.search(r"VGA compatible controller|3D controller|Display controller", line):
            continue
        m = re.search(r"\[([0-9a-fA-F]{4}):([0-9a-fA-F]{4})\]", line)
        if m:
            ids.append(f"0x{m.group(1).lower()}:0x{m.group(2).lower()}")
    return "|".join(ids)


def gpu_cache(ttl=GPU_CACHE_TTL, fingerprint=None):
    """(gpus, stale) from ~/.cache/migaki/gpus.json without invoking vulkaninfo."""
    try:
        with open(paths.GPU_CACHE, encoding="utf-8") as f:
            data = json.load(f)
        gpus = data.get("gpus")
        ts = float(data.get("ts", 0))
        fp = data.get("fingerprint", "")
    except (OSError, ValueError, TypeError):
        return None, True
    if not isinstance(gpus, list) or len(gpus) < 2:
        return None, True
    stale = (time.time() - ts) > ttl
    if fingerprint is not None and fp != fingerprint:
        stale = True
    return gpus, stale


def save_gpu_cache(gpus, fingerprint="", details=None):
    """Persist a real GPU list (>1 entry) and optional PCI details for the next launch."""
    if not isinstance(gpus, list) or len(gpus) < 2:
        return
    try:
        os.makedirs(os.path.dirname(paths.GPU_CACHE), exist_ok=True)
        tmp = paths.GPU_CACHE + ".tmp"
        payload = {"ts": time.time(), "fingerprint": fingerprint, "gpus": gpus}
        if details:
            payload["details"] = details
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        os.replace(tmp, paths.GPU_CACHE)
    except OSError:
        pass


PROTON_DIRS = (
    paths.PROTON_DIR,
    "~/.local/share/Steam/compatibilitytools.d",
    "~/.steam/steam/compatibilitytools.d",
    "~/.steam/root/compatibilitytools.d",
    "~/.var/app/com.valvesoftware.Steam/data/Steam/compatibilitytools.d",
    "/usr/share/steam/compatibilitytools.d",
    "/usr/local/share/steam/compatibilitytools.d",
)


def proton_wow64_capable(path):
    """True when a Proton dir can run 32-bit PE through new WoW64."""
    if not os.path.isdir(path):
        return False
    if os.path.isfile(os.path.join(path, "files", "bin-wow64", "wine")):
        return True
    try:
        with open(os.path.join(path, "proton"), encoding="utf-8", errors="replace") as f:
            if "PROTON_USE_WOW64" in f.read():
                return True
    except OSError:
        pass
    return (
        os.path.isfile(os.path.join(path, "files", "bin", "wine"))
        and not os.path.exists(os.path.join(path, "files", "bin", "wine64"))
    )


def list_protons():
    """Pinned umu-managed entry first, then one per detected Proton build."""
    out = [{"label": "umu-managed (UMU-Proton)", "value": "", "wow64": True}]
    seen = set()
    found = []
    for root in PROTON_DIRS:
        root = os.path.expanduser(root)
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for name in names:
            d = os.path.join(root, name)
            real = os.path.realpath(d)
            if real in seen or not os.path.isdir(d):
                continue
            proton = os.path.join(d, "proton")
            if not (os.path.isfile(proton) and os.access(proton, os.X_OK)):
                continue
            seen.add(real)
            found.append({"label": name, "value": d, "wow64": proton_wow64_capable(d)})
    found.sort(key=lambda e: e["label"].lower())
    out.extend(found)
    return out


def locale_available(loc: str) -> bool:
    """True when `loc` is generated on the host (`locale -a`)."""
    if not loc:
        return True
    want = loc.lower().replace(".utf-8", ".utf8")
    try:
        out = subprocess.run(["locale", "-a"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    return want in {line.strip().lower() for line in out.splitlines()}


def detect(path):
    """Pure-Python engine detection returning `(engine, runner, confidence, root, detail)`."""
    if not path:
        return None
    return detect_mod.detect_engine(path)


def launch_target(path):
    """Resolve the concrete launch target for a game path."""
    return detect_mod.launch_target(path)


def reconcile(path, runner):
    """Reconcile a chosen `(path, runner)` pair."""
    return detect_mod.reconcile(path, runner)
