"""Shared paths, constants, and metadata for Migaki."""
import os

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
SHADERS_DIR = os.path.join(REPO_ROOT, "shaders")
PRESETS_JSON = os.path.join(SHADERS_DIR, "presets.json")

CONFIG_DIR = os.environ.get("MIGAKI_CONFIG_DIR") or os.path.expanduser("~/.config/migaki")
GAMES_JSON = os.environ.get("MIGAKI_GAMES_JSON") or os.path.join(CONFIG_DIR, "games.json")
CONFIG_JSON = os.environ.get("MIGAKI_CONFIG_JSON") or os.path.join(CONFIG_DIR, "config.json")
TOOLS_STATE_JSON = os.environ.get("MIGAKI_TOOLS_STATE_JSON") or os.path.join(CONFIG_DIR, "tools_state.json")
PROVIDER_AUTH_JSON = os.environ.get("MIGAKI_PROVIDER_AUTH_JSON") or os.path.join(CONFIG_DIR, "provider_auth.json")

CACHE_DIR = os.environ.get("MIGAKI_CACHE_DIR") or os.path.expanduser("~/.cache/migaki")
ICON_CACHE = os.environ.get("MIGAKI_ICON_CACHE") or os.path.join(CACHE_DIR, "icons")
COVERS_DIR = os.environ.get("MIGAKI_COVERS_DIR") or os.path.join(CACHE_DIR, "covers")
GPU_CACHE = os.path.join(CACHE_DIR, "gpus.json")
URM_CACHE_DIR = os.path.join(CACHE_DIR, "urm")
DOWNLOAD_CACHE_DIR = os.path.join(CACHE_DIR, "downloads")

RUNTIME_DIR = os.path.join(REPO_ROOT, "runtime")
DATA_DIR = RUNTIME_DIR
BACKUPS_DIR = os.path.join(RUNTIME_DIR, "backups")
PREFIXES_DIR = os.path.join(RUNTIME_DIR, "prefixes")
DEFAULT_PREFIX = os.path.join(PREFIXES_DIR, "default")
PROTON_DIR = os.path.join(RUNTIME_DIR, "proton")
RPGMAKER_DIR = os.path.join(RUNTIME_DIR, "rpgmaker-linux")
NWJS_DIR = os.path.join(RUNTIME_DIR, "nwjs")

# Per-game upscale profile (observed resolution + recommendation) and the
# gamescope fork install built by gamescope/build.sh.
UPSCALE_JSON = os.path.join(CONFIG_DIR, "upscale.json")
UPSCALE_LOG_DIR = os.path.join(CACHE_DIR, "upscale")
_LEGACY_GAMESCOPE_DIR = os.path.expanduser("~/.local/lib/migaki/gamescope")
GAMESCOPE_DIR = (
    os.path.join(RUNTIME_DIR, "gamescope")
    if os.path.exists(os.path.join(RUNTIME_DIR, "gamescope", "bin", "gamescope"))
    or not os.path.exists(os.path.join(_LEGACY_GAMESCOPE_DIR, "bin", "gamescope"))
    else _LEGACY_GAMESCOPE_DIR
)
GAMESCOPE_BIN = os.path.join(GAMESCOPE_DIR, "bin", "gamescope")


def gamescope_bin() -> str:
    """Resolve the active gamescope binary honoring `MIGAKI_GAMESCOPE`."""
    return os.environ.get("MIGAKI_GAMESCOPE") or GAMESCOPE_BIN


def shader_dir() -> str:
    """Resolve the active shader directory honoring `MIGAKI_SHADER_DIR`."""
    return os.environ.get("MIGAKI_SHADER_DIR") or SHADERS_DIR

RUNNERS = {
    "proton": "Windows games (D3D9-12/Vulkan filtered; OpenGL runs unfiltered)",
    "rpgmaker": "RPGMaker dirs (MV/MZ filtered; other engines redirect)",
    "native": "Linux executables (Vulkan direct; OpenGL via Zink; 64-bit only)",
}

# Structured metadata for each shader variant so GUI and CLI share one source
# of truth for badges, target resolutions, relative GPU cost (1..8), and notes.
VARIANT_CATALOG = (
    {"id": "S", "family": "cnn", "badge": "CNN", "tier": "Light", "res": "480p – 720p", "cost": 1,
     "note": "Lightest neural network; fast on integrated GPUs and small windows."},
    {"id": "M", "family": "cnn", "badge": "CNN", "tier": "Balanced", "res": "720p – 900p", "cost": 2,
     "note": "Balanced sharpness and speed; great default for 720p/768p visual novels."},
    {"id": "L", "family": "cnn", "badge": "CNN", "tier": "Sharp", "res": "900p – 1080p", "cost": 3,
     "note": "Strong line and texture reconstruction; ideal for 1080p visual novels."},
    {"id": "VL", "family": "cnn", "badge": "CNN", "tier": "Very Large", "res": "1080p – 1440p", "cost": 6,
     "note": "Larger network for fine high-res detail; high GPU cost."},
    {"id": "UL", "family": "cnn", "badge": "CNN", "tier": "Ultra", "res": "1440p – 4K", "cost": 8,
     "note": "Heaviest network; maximum quality and VRAM/GPU usage."},
    {"id": "Soft_S", "family": "soft", "badge": "SOFT", "tier": "Light", "res": "480p – 720p", "cost": 1,
     "note": "Soft-tuned light network for aliased or downscaled art."},
    {"id": "Soft_M", "family": "soft", "badge": "SOFT", "tier": "Balanced", "res": "720p – 900p", "cost": 2,
     "note": "Soft-tuned balanced network; reduces ringing on gradients."},
    {"id": "Soft_L", "family": "soft", "badge": "SOFT", "tier": "Sharp", "res": "900p – 1080p", "cost": 3,
     "note": "Soft-tuned strong network for soft artwork and blurred backgrounds."},
    {"id": "Soft_VL", "family": "soft", "badge": "SOFT", "tier": "Very Large", "res": "1080p – 1440p", "cost": 6,
     "note": "Soft-tuned very large network; heavy GPU cost."},
    {"id": "Soft_UL", "family": "soft", "badge": "SOFT", "tier": "Ultra", "res": "1440p – 4K", "cost": 8,
     "note": "Soft-tuned ultra network; heaviest GPU cost."},
    {"id": "Clear_Restore", "family": "clear", "badge": "3D", "tier": "Restore", "res": "Native 3D", "cost": 2,
     "note": "3D: deband + denoised luma sharpen + edge-stopped clarity."},
    {"id": "Clear_Restore_AA", "family": "clear", "badge": "3D", "tier": "Restore + AA", "res": "Native 3D", "cost": 4,
     "note": "3D: deband + SMAA + denoised sharpen + edge-stopped clarity."},
    {"id": "Clear_Restore_Vivid", "family": "clear", "badge": "3D", "tier": "Restore Vivid", "res": "Native 3D", "cost": 3,
     "note": "3D: deband + denoised sharpen + clarity + gentle vibrance."},
)

VARIANT_NOTES = {entry["id"]: entry["note"] for entry in VARIANT_CATALOG}

LOCALES = (
    "ja_JP.UTF-8", "zh_CN.UTF-8", "zh_TW.UTF-8", "ko_KR.UTF-8",
    "pt_BR.UTF-8", "en_US.UTF-8", "es_ES.UTF-8", "fr_FR.UTF-8",
    "de_DE.UTF-8", "ru_RU.UTF-8",
)

VKBASALT_ENV_VARS = (
    "VK_ADD_LAYER_PATH",
    "VK_INSTANCE_LAYERS",
    "ENABLE_VKBASALT",
    "VKBASALT_CONFIG_FILE",
)


def tool_path(current=None):
    """PATH with ~/.local/bin ensured.

    A GUI launched from the desktop inherits a session PATH that often omits
    ~/.local/bin, so user-installed tools (rpgmaker-linux, …) would not
    resolve in the runners it spawns. Prepends the dir only when missing, so a
    good PATH is left untouched.
    """
    local_bin = os.path.expanduser("~/.local/bin")
    path = os.environ.get("PATH", "") if current is None else current
    parts = [p for p in path.split(os.pathsep) if p]
    if local_bin not in parts:
        parts.insert(0, local_bin)
    return os.pathsep.join(parts)
