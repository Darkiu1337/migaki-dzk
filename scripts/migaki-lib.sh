#!/bin/bash
# migaki-lib.sh — shared core for the Migaki launchers.
# Source it:  SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
#             source "$SCRIPT_DIR/migaki-lib.sh"
# Not meant to be executed directly.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  echo "migaki-lib.sh is a library, source it instead of running it." >&2
  exit 1
fi

_MIGAKI_LIB_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MIGAKI_ROOT="$(cd "$_MIGAKI_LIB_DIR/.." && pwd)"
MIGAKI_RUNTIME_DIR="$MIGAKI_ROOT/runtime"
unset _MIGAKI_LIB_DIR

# Desktop-launched sessions often omit ~/.local/bin from PATH; user tools
# installed there (rpgmaker-linux, …) must still resolve when a runner is
# spawned from the GUI rather than a login shell.
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) PATH="$HOME/.local/bin:$PATH" ;;
esac

# User config (~/.config/migaki/config.json, optional). Keys: prefix, proton,
# layer_dir, shader_dir, wow64, wayland. Missing file/keys fall back to builtins below.
MIGAKI_CONFIG="$HOME/.config/migaki/config.json"
_MIGAKI_CFG_CACHE_PATH=""
_MIGAKI_CFG_LOADED=0
_MIGAKI_CFG_KEYS=""
ak_config_load_once() {
  if [ "$_MIGAKI_CFG_LOADED" = "1" ] && [ "$_MIGAKI_CFG_CACHE_PATH" = "$MIGAKI_CONFIG" ]; then
    return 0
  fi
  _MIGAKI_CFG_CACHE_PATH="$MIGAKI_CONFIG"
  _MIGAKI_CFG_LOADED=1
  if [ ! -f "$MIGAKI_CONFIG" ]; then
    _MIGAKI_CFG_KV=""
    return 0
  fi
  _MIGAKI_CFG_KV="$(python3 - "$MIGAKI_CONFIG" <<'PY' 2>/dev/null || true
import json, sys
try:
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                continue
            s = "" if v is None else str(v)
            if "\n" not in s and "\x1f" not in s and "\x1e" not in s:
                sys.stdout.write(f"{k}\x1f{s}\x1e")
except Exception:
    pass
PY
)"
}

ak_config_get() {
  local key="$1" default="${2:-}"
  ak_config_load_once
  if [ -n "$_MIGAKI_CFG_KV" ]; then
    local rest="$_MIGAKI_CFG_KV" entry ek ev
    while [ -n "$rest" ]; do
      entry="${rest%%$'\x1e'*}"
      if [ "$entry" = "$rest" ]; then
        rest=""
      else
        rest="${rest#*$'\x1e'}"
      fi
      ek="${entry%%$'\x1f'*}"
      if [ "$ek" = "$key" ]; then
        ev="${entry#*$'\x1f'}"
        printf '%s' "$ev"
        return 0
      fi
    done
  fi
  printf '%s' "$default"
}

# Shader dir: explicit env wins, then config shader_dir, then the repo checkout
# (always fresh after git pull), then the deployed XDG dir (standalone installs).
# Preload config in the parent shell so every $(ak_config_get ...) inherits the cache.
ak_config_load_once
_MIGAKI_XDG_SHADERS="$HOME/.local/share/gamescope/reshade/Shaders"
_MIGAKI_CFG_SHADERS="$(ak_config_get shader_dir "")"
if [ -n "${MIGAKI_SHADER_DIR:-}" ]; then
  : # kept as-is
elif [ -n "$_MIGAKI_CFG_SHADERS" ] && [ -d "$_MIGAKI_CFG_SHADERS" ]; then
  MIGAKI_SHADER_DIR="$_MIGAKI_CFG_SHADERS"
elif [ -d "$MIGAKI_ROOT/shaders" ] && [ -f "$MIGAKI_ROOT/shaders/Anime4K_Restore_L.fx" ]; then
  MIGAKI_SHADER_DIR="$MIGAKI_ROOT/shaders"
elif [ -d "$_MIGAKI_XDG_SHADERS" ]; then
  MIGAKI_SHADER_DIR="$_MIGAKI_XDG_SHADERS"
else
  MIGAKI_SHADER_DIR="$MIGAKI_ROOT/shaders"
fi
unset _MIGAKI_XDG_SHADERS _MIGAKI_CFG_SHADERS

ak_die() { echo "error: $*" >&2; exit 1; }
ak_log() { echo "migaki: $*" >&2; }

ak_need() {
  command -v "$1" >/dev/null 2>&1 || ak_die "required tool '$1' not found on PATH"
}

# Locale handling for the game. HOST_LC_ALL is the pressure-vessel host-locale
# hint: forcing a locale the host has not generated makes some engines
# (Emote/.NET, e.g. mlove) exit in ~1s, while LANG alone is tolerated
# (docs/limits.md). So HOST_LC_ALL is only exported for a locale the host can
# actually provide; otherwise the caller is warned to generate it.
ak_locale_available() {
  local loc="$1" want
  [ -n "$loc" ] || return 1
  command -v locale >/dev/null 2>&1 || return 1
  want="$(printf '%s' "$loc" | tr 'A-Z' 'a-z' | sed 's/\.utf-8$/.utf8/')"
  locale -a 2>/dev/null | tr 'A-Z' 'a-z' | grep -qxF "$want"
}

ak_locale_env() {
  local loc="$1"
  [ -n "$loc" ] || return 0
  export LANG="$loc"
  if [ -n "${MIGAKI_NO_HOST_LC_ALL:-}" ]; then
    unset HOST_LC_ALL
    return 0
  fi
  if ak_locale_available "$loc"; then
    export HOST_LC_ALL="$loc"
  else
    unset HOST_LC_ALL
    ak_log "warning: locale $loc is not generated on this system; leaving HOST_LC_ALL unset so the game can start. To force the locale, add '$loc UTF-8' to /etc/locale.gen and run: sudo locale-gen"
  fi
}

# New WoW64 (default): run 32-bit Windows PE inside the single 64-bit host
# process, so Wine forwards its Vulkan calls to the 64-bit loader and the
# 64-bit vkBasalt hooks 32-bit D3D9 too. Requires a 64-bit prefix; a legacy
# win32 prefix (new WoW64-unsupported) keeps old WoW64. Opt out with
# `wow64=0` / --no-wow64. Why: docs/limits.md.
# Resolve the configured `proton` value to an absolute Proton directory:
# accepts a path or a bare build name (searched in the common
# compatibilitytools.d dirs). Prints the path, or nothing (return 1) when it
# cannot be resolved — callers then fall back to the umu-managed UMU-Proton.
ak_proton_resolve() {
  local p="$1" d
  [ -n "$p" ] || return 1
  if [ -d "$p" ] && { [ -x "$p/proton" ] || [ -x "$p/proton.sh" ]; }; then
    printf '%s' "$p"
    return 0
  fi
  for d in "$MIGAKI_RUNTIME_DIR/proton" \
           "$HOME/.local/share/Steam/compatibilitytools.d" \
           "$HOME/.steam/steam/compatibilitytools.d" \
           "$HOME/.steam/root/compatibilitytools.d" \
           "$HOME/.var/app/com.valvesoftware.Steam/data/Steam/compatibilitytools.d" \
           "/usr/share/steam/compatibilitytools.d" \
           "/usr/local/share/steam/compatibilitytools.d"; do
    [ -d "$d/$p" ] || continue
    if [ -x "$d/$p/proton" ] || [ -x "$d/$p/proton.sh" ]; then
      printf '%s' "$d/$p"
      return 0
    fi
  done
  return 1
}

# True when a Proton build can run 32-bit PE through new WoW64. An explicit
# value that isn't a local dir is NOT assumed capable: the runner resolves the
# path first and otherwise falls back to umu-managed (docs/limits.md).
ak_proton_wow64_capable() {
  local p="$1"
  [ -n "$p" ] || return 0
  [ -d "$p" ] || return 1
  [ -x "$p/files/bin-wow64/wine" ] && return 0
  grep -qa 'PROTON_USE_WOW64' "$p/proton" 2>/dev/null && return 0
  # A 64-bit-only build (no wine64 loader) always runs new WoW64.
  [ -e "$p/files/bin/wine" ] && [ ! -e "$p/files/bin/wine64" ] && return 0
  return 1
}

ak_wow64_env() {
  local prefix="$1" want="${2:-1}"
  if [ "$want" != "1" ]; then
    ak_log "wow64: off (old WoW64 — 32-bit titles need a 32-bit vkBasalt)"
    return 0
  fi
  if [ -f "$prefix/system.reg" ] && grep -qa '#arch=win32' "$prefix/system.reg"; then
    ak_log "wow64: prefix is win32 — using old WoW64 (new WoW64 needs a 64-bit prefix)"
    return 0
  fi
  export WINEARCH=wow64
  export PROTON_USE_WOW64=1
  ak_log "wow64: on (32-bit titles route through the 64-bit Vulkan loader)"
}

# Native Wine Wayland driver (opt-in, default off): sets PROTON_ENABLE_WAYLAND=1
# on Wayland sessions so Proton uses winewayland.drv instead of XWayland.
# Skipped inside gamescope (which presents via XWayland) so windows do not
# escape gamescope onto the host compositor.
ak_wayland_env() {
  local want="${1:-0}"
  if [ "$want" != "1" ]; then
    unset PROTON_ENABLE_WAYLAND PROTON_USE_WAYLAND
    return 0
  fi
  if [ -n "${MIGAKI_GAMESCOPE_RENDER:-}" ]; then
    unset PROTON_ENABLE_WAYLAND PROTON_USE_WAYLAND
    ak_log "wayland: ignored inside gamescope (gamescope renders via XWayland)"
    return 0
  fi
  if [ -z "${WAYLAND_DISPLAY:-}" ]; then
    unset PROTON_ENABLE_WAYLAND PROTON_USE_WAYLAND
    ak_log "wayland: requested but WAYLAND_DISPLAY is unset — falling back to X11/XWayland"
    return 0
  fi
  export PROTON_ENABLE_WAYLAND=1
  ak_log "wayland: on (PROTON_ENABLE_WAYLAND=1 — native Wine Wayland driver)"
}

# Kill leftover processes of a previous run of the SAME game (best effort).
# The token is matched against full command lines; the first character is
# bracketed so pkill can never match our own command line. This process and
# every ancestor are always spared: under the 2x upscale wrapper the runner is
# a grandchild of `gamescope-migaki.sh`, whose own argv carries the game path
# (it is the shell that records what the run observed), so killing the whole
# match set used to SIGKILL the wrapper two seconds into every launch.
# Never fails (missing pgrep/pkill included).
# Example: ak_kill_strays "Spooky Milk Life" ; ak_kill_strays "nw --ozone-platform"
ak_kill_strays() {
  # Clean up only processes of this game/session: matching the full game path
  # in argv (Unix or Wine separators) or an NW.js child whose cwd is the game
  # directory. Never kills generic processes like every NW.js app.
  local token="$1"
  [ -n "$token" ] || return 0
  case "$token" in
    "nw --ozone-platform") return 0 ;;
  esac
  local _killed
  _killed="$(env PYTHONPATH="$MIGAKI_ROOT" python3 - "$token" <<'PY' 2>/dev/null || true
import sys
from core import process
print("1" if process.kill_strays(sys.argv[1]) else "")
PY
)"
  if [ "$_killed" = "1" ]; then
    ak_log "cleaned stray processes matching '$token'"
  fi
  return 0
}

ak_kill_strays_multi() {
  local -a tokens=()
  local tok seen t
  for tok in "$@"; do
    [ -n "$tok" ] || continue
    case "$tok" in
      "nw --ozone-platform") continue ;;
    esac
    seen=0
    for t in "${tokens[@]}"; do
      if [ "$t" = "$tok" ]; then seen=1; break; fi
    done
    [ "$seen" = "0" ] && tokens+=("$tok")
  done
  [ "${#tokens[@]}" -gt 0 ] || return 0
  local _killed
  _killed="$(env PYTHONPATH="$MIGAKI_ROOT" python3 - "${tokens[@]}" <<'PY' 2>/dev/null || true
import sys
from core import process
for tok in sys.argv[1:]:
    if process.kill_strays(tok):
        print(tok)
PY
)"
  if [ -n "$_killed" ]; then
    while IFS= read -r tok; do
      [ -n "$tok" ] && ak_log "cleaned stray processes matching '$tok'"
    done <<< "$_killed"
  fi
  return 0
}

# Locate the vkBasalt layer manifest in effect: explicit layer_dir first,
# then the system implicit-layer dirs (case-insensitive: the source build
# installs vkBasalt.json, which exact-case globs miss). Prints the path,
# or nothing when no layer is registered.
ak_vkbasalt_manifest() {
  local dir d hit
  dir="$(ak_config_get layer_dir "")"
  if [ -n "$dir" ] && [ -f "$dir/vkBasalt.json" ]; then
    printf '%s' "$dir/vkBasalt.json"
    return 0
  fi
  for d in "$HOME/.config/vulkan/implicit_layer.d" "$HOME/.local/share/vulkan/implicit_layer.d" \
           /usr/local/share/vulkan/implicit_layer.d /usr/share/vulkan/implicit_layer.d; do
    [ -d "$d" ] || continue
    hit="$(find "$d" -maxdepth 1 -iname '*vkbasalt*.json' -print -quit 2>/dev/null)"
    if [ -n "$hit" ]; then
      printf '%s' "$hit"
      return 0
    fi
  done
  return 1
}

# Resolve a layer manifest's library_path to an existing file: absolute
# paths directly, bare filenames via ldconfig + standard lib dirs.
# Prints the path, or nothing when the registration is broken.
ak_vkbasalt_lib() {
  local manifest="$1" lib p d
  [ -f "$manifest" ] || return 1
  lib="$(python3 - "$manifest" <<'EOF'
import json, sys
print(json.load(open(sys.argv[1]))["layer"]["library_path"])
EOF
)" 2>/dev/null || return 1
  case "$lib" in
    /*)
      [ -f "$lib" ] && printf '%s' "$lib" && return 0
      return 1
      ;;
    *)
      p="$(ldconfig -p 2>/dev/null | awk -v L="$lib" '$1 == L { print $NF; exit }')"
      if [ -n "$p" ] && [ -f "$p" ]; then
        printf '%s' "$p"
        return 0
      fi
      for d in /usr/lib /usr/lib64 "$HOME/.local/lib" "$HOME/.local/lib64"; do
        if [ -f "$d/$lib" ]; then
          printf '%s' "$d/$lib"
          return 0
        fi
      done
      return 1
      ;;
  esac
}

# Print a DXVK device-name substring for the discrete GPU (NVIDIA preferred),
# or nothing when none is detectable (caller then leaves DXVK unfiltered).
# vulkaninfo deviceType picks real discrete GPUs; the ICD fallback only
# yields vendor substrings, which is all DXVK_FILTER_DEVICE_NAME needs.
ak_discrete_gpu_name() {
  # Check cached GPU list keyed by DRM sysfs fingerprint before invoking vulkaninfo
  # (avoids both startup latency and waking a sleeping dGPU when already cached).
  local _cache="$HOME/.cache/migaki/gpus.json"
  if [ -f "$_cache" ]; then
    local _cached
    _cached="$(env PYTHONPATH="$MIGAKI_ROOT" python3 - "$_cache" <<'PY' 2>/dev/null || true
import glob, json, os, sys
cache_path = sys.argv[1]
try:
    try:
        from core import system as _system
        fp = _system.gpu_fingerprint()
    except Exception:
        parts = []
        for d in sorted(glob.glob("/sys/class/drm/card*/device")):
            vp, dp = os.path.join(d, "vendor"), os.path.join(d, "device")
            if os.path.isfile(vp) and os.path.isfile(dp):
                v = open(vp).read().strip().lower()
                dev = open(dp).read().strip().lower()
                parts.append(f"{v}:{dev}")
        fp = "|".join(parts)
    data = json.load(open(cache_path, encoding="utf-8"))
    if isinstance(data, dict) and data.get("fingerprint") == fp:
        details = data.get("details") or []
        disc = [g.get("name", "") for g in details if isinstance(g, dict) and g.get("type") == "DISCRETE_GPU" and g.get("name")]
        nvidia = [n for n in disc if "NVIDIA" in n]
        if nvidia or disc:
            print((nvidia or disc)[0])
except Exception:
    pass
PY
)"
    if [ -n "$_cached" ]; then
      printf '%s' "$_cached"
      return 0
    fi
  fi
  if command -v vulkaninfo >/dev/null 2>&1; then
    local pick
    pick="$(vulkaninfo --summary 2>/dev/null | python3 -c '
import re, sys
gpus, cur = [], {}
for line in sys.stdin:
    s = line.strip()
    if re.match(r"^(GPU\d+:|GPU id)", s):
        if cur:
            gpus.append(cur)
        cur = {}
    elif s.startswith("deviceName"):
        if "name" in cur:
            gpus.append(cur)
            cur = {}
        cur["name"] = s.split("=", 1)[1].strip()
    elif s.startswith("deviceType"):
        t = s.split("=", 1)[1].strip()
        cur["type"] = t.split("PHYSICAL_DEVICE_TYPE_")[-1]
if cur:
    gpus.append(cur)
disc = [g["name"] for g in gpus if g.get("type") == "DISCRETE_GPU" and g.get("name")]
nvidia = [n for n in disc if "NVIDIA" in n]
print((nvidia or disc or [""])[0])
')" 2>/dev/null
    if [ -n "$pick" ]; then
      printf '%s' "$pick"
      return 0
    fi
  fi
  if ls /usr/share/vulkan/icd.d/nvidia_icd*.json >/dev/null 2>&1; then
    printf 'NVIDIA'
    return 0
  fi
  if ls /usr/share/vulkan/icd.d/radeon_icd*.json /usr/share/vulkan/icd.d/amd_icd*.json >/dev/null 2>&1; then
    printf 'AMD'
    return 0
  fi
  return 1
}

# Vendor of the GLX/XWayland renderer — the GPU the X server draws with. On a
# hybrid laptop this can differ from the GPU that owns the physical output
# (see ak_connector_gpu_vendors / ak_output_gpu_vendor). Prints nvidia|amd|
# intel, or nothing (returns 1) when glxinfo is unavailable.
ak_display_gpu_vendor() {
  command -v glxinfo >/dev/null 2>&1 || return 1
  local r
  r="$(glxinfo -B 2>/dev/null | sed -n 's/^OpenGL renderer string: //p' | head -n 1)"
  [ -n "$r" ] || return 1
  case "$r" in
    *NVIDIA*) printf 'nvidia' ;;
    *AMD*|*Radeon*|*ATI*) printf 'amd' ;;
    *Intel*) printf 'intel' ;;
    *) return 1 ;;
  esac
}

# Vendors of GPUs that own a connected AND enabled DRM connector — the GPUs
# actually driving a display. Prints one vendor token per line (deduped).
# Empty when sysfs has no DRM connectors; callers fall back to the GLX vendor.
ak_connector_gpu_vendors() {
  local d card vend st en
  for d in /sys/class/drm/card*-*; do
    [ -f "$d/status" ] || continue
    IFS= read -r st < "$d/status" 2>/dev/null || continue
    [ "$st" = "connected" ] || continue
    if [ -f "$d/enabled" ]; then
      IFS= read -r en < "$d/enabled" 2>/dev/null || en=""
      [ "$en" = "enabled" ] || continue
    fi
    card="${d##*/}"; card="${card%%-*}"
    IFS= read -r vend < "/sys/class/drm/$card/device/vendor" 2>/dev/null || continue
    case "$vend" in
      0x10de) printf 'nvidia\n' ;;
      0x1002) printf 'amd\n' ;;
      0x8086) printf 'intel\n' ;;
    esac
  done | sort -u
}

# Every vendor that can legitimately be asked to present a window: the GPUs
# driving an active output, plus the X11/XWayland (GLX) renderer.
ak_present_gpu_vendors() {
  { ak_connector_gpu_vendors; ak_display_gpu_vendor 2>/dev/null || true; } | sort -u
}

# Preferred vendor for an 'auto' GPU pick: the GLX/XWayland GPU when it drives
# an active output, else the first output-driving GPU, else the GLX GPU.
# This matters on a hybrid laptop whose only enabled output hangs off the dGPU
# while the compositor renders on the iGPU.
ak_output_gpu_vendor() {
  local vs glx
  vs="$(ak_connector_gpu_vendors)"
  if [ -z "$vs" ]; then ak_display_gpu_vendor; return $?; fi
  case "$vs" in
    *$'\n'*) ;;
    *) printf '%s' "$vs"; return 0 ;;
  esac
  glx="$(ak_display_gpu_vendor 2>/dev/null || true)"
  if [ -n "$glx" ] && printf '%s\n' "$vs" | grep -qx "$glx"; then
    printf '%s' "$glx"; return 0
  fi
  printf '%s' "$(printf '%s\n' "$vs" | head -n 1)"
}

# Preset family manifest (Clear: 3D-clarity effect chains, see the file's
# comments). Prefer the repo copy so tuning shaders/presets.json takes effect
# on the next launch; a deployed copy is the fallback for standalone installs.
ak_preset_json() {
  if [ -f "$MIGAKI_ROOT/shaders/presets.json" ]; then
    printf '%s' "$MIGAKI_ROOT/shaders/presets.json"
  else
    printf '%s' "$MIGAKI_SHADER_DIR/presets.json"
  fi
}

# True when <name> is a preset in the manifest (Restore variants are not).
ak_is_preset() {
  local name="$1" manifest
  [ -n "$name" ] || return 1
  case "$name" in
    S|M|L|Soft_S|Soft_M|Soft_L|VL|UL|Soft_VL|Soft_UL) return 1 ;;
  esac
  manifest="$(ak_preset_json)"
  [ -f "$manifest" ] || return 1
  python3 - "$manifest" "$name" <<'EOF' 2>/dev/null
import json, sys
try:
    data = json.load(open(sys.argv[1]))
except (OSError, ValueError):
    sys.exit(1)
sys.exit(0 if isinstance(data, dict) and sys.argv[2] in data else 1)
EOF
}

# Render a preset's vkBasalt conf: an ordered effect chain of built-ins (cas,
# smaa, ...) plus optional custom .fx shaders and their params. Kept in one
# place so future presets need only a presets.json entry.
ak_render_preset_conf() { # <preset> <conf> <shader_dir> [repo_shader_dir]
  local preset="$1" conf="$2" shader_dir="$3" repo_dir="${4:-$MIGAKI_ROOT/shaders}" manifest
  manifest="$(ak_preset_json)"
  python3 - "$manifest" "$preset" "$conf" "$shader_dir" "$repo_dir" <<'EOF'
import json, os, sys
manifest, preset, conf, shader_dir, repo_dir = sys.argv[1:6]
try:
    data = json.load(open(manifest))
    p = data[preset]
except (OSError, ValueError, KeyError, TypeError):
    sys.exit(3)
shader_dir = shader_dir.rstrip("/")
repo_dir = repo_dir.rstrip("/")
lines = ["# generated by migaki — Clear preset: %s" % preset,
         "# 3D clarity chain; edit shaders/presets.json, not this copy.",
         "effects = " + ":".join(p["effects"])]
for name, fname in (p.get("shaders") or {}).items():
    if os.path.isabs(fname):
        path = fname
    else:
        # Prefer the repo copy (so tuning ClearColor.fx applies on relaunch);
        # fall back to the deployed shader dir for standalone installs.
        path = os.path.join(repo_dir, fname)
        if not os.path.exists(path):
            path = os.path.join(shader_dir, fname)
    lines.append("%s = %s" % (name, path))
for key, val in (p.get("params") or {}).items():
    lines.append("%s = %s" % (key, val))
lines += ["reshadeTexturePath = %s" % shader_dir,
          "reshadeIncludePath = %s" % shader_dir,
          "depthCapture = off",
          "toggleKey = Home",
          "enableOnLaunch = True"]
open(conf, "w").write("\n".join(lines) + "\n")
EOF
}

# Validate a filter name: a Restore variant (S, M, L, Soft_S, Soft_M, Soft_L,
# VL, UL, Soft_VL, Soft_UL) or a Clear preset from shaders/presets.json.
# Unknown names die here (once).
ak_variant() {
  local v="${1:-L}"
  case "$v" in
    S|M|L|Soft_S|Soft_M|Soft_L|VL|UL|Soft_VL|Soft_UL) printf '%s' "$v"; return 0 ;;
    Clear) v="Clear_Restore" ;;
    Clear_Vivid) v="Clear_Restore_Vivid" ;;
    Clear_AA) v="Clear_Restore_AA" ;;
  esac
  if ak_is_preset "$v"; then
    printf '%s' "$v"
    return 0
  fi
  ak_die "unknown variant '$v' (Restore: S, M, L, Soft_S, Soft_M, Soft_L, VL, UL, Soft_VL, Soft_UL; Clear presets: see shaders/presets.json)"
}

# Set up vkBasalt layer env for the given variant or preset.
# Structural off switch: with DISABLE_VKBASALT=1 set, export nothing and
# scrub any inherited layer variables, so the loader never sees vkBasalt.
# (Relying on the loader's disable flag is unreliable for explicitly-listed
# layers, which is how uninstalled builds are loaded.)
ak_vkbasalt_env() {
  if [ -n "${DISABLE_VKBASALT:-}" ]; then
    unset VK_ADD_LAYER_PATH VK_INSTANCE_LAYERS ENABLE_VKBASALT VKBASALT_CONFIG_FILE
    return 0
  fi
  local variant="$1"
  local confdir="${MIGAKI_VKBASALT_CONF_DIR:-$HOME/.config/migaki}"
  mkdir -p "$confdir"
  local conf="$confdir/vkbasalt-${variant}.conf"
  local tmpconf="$confdir/.vkbasalt-${variant}.conf.$$"
  if ak_is_preset "$variant"; then
    ak_render_preset_conf "$variant" "$tmpconf" "$MIGAKI_SHADER_DIR" \
      || { rm -f "$tmpconf"; ak_die "failed to render preset '$variant' (check shaders/presets.json)"; }
  else
    local shader="$MIGAKI_SHADER_DIR/Anime4K_Restore_${variant}.fx"
    [ -f "$shader" ] || ak_die "shader missing: $shader"
    sed -e "s|@SHADER_DIR@|$(dirname "$shader")|g" -e "s|@VARIANT@|$variant|g" \
      "$MIGAKI_ROOT/shaders/vkbasalt.conf.in" > "$tmpconf"
  fi
  mv -f "$tmpconf" "$conf"
  local layer_dir
  layer_dir="$(ak_config_get layer_dir "")"
  local manifest lib
  manifest="$(ak_vkbasalt_manifest)" \
    || ak_die "no vkBasalt layer found (set layer_dir in $MIGAKI_CONFIG or install vkbasalt; see requirements.md)"
  lib="$(ak_vkbasalt_lib "$manifest")" \
    || ak_die "vkBasalt layer registered at $manifest but its library is missing (reinstall vkbasalt; run: migaki doctor)"
  if [ -n "$layer_dir" ] && [ "$manifest" = "$layer_dir/vkBasalt.json" ]; then
    export VK_ADD_LAYER_PATH="$layer_dir"
    export VK_INSTANCE_LAYERS="VK_LAYER_VKBASALT_post_processing"
  else
    unset VK_ADD_LAYER_PATH VK_INSTANCE_LAYERS
  fi
  export ENABLE_VKBASALT=1
  export VKBASALT_CONFIG_FILE="$conf"
}

# Find a wineserver for a Proton prefix: the resolved PROTON first, then any
# compatibilitytools.d build, then PATH. A stale wineserver wedges the next
# container.
ak_wineserver_bin() { # [proton-dir]
  local p="$1" f
  [ -n "$p" ] && [ -x "$p/files/bin/wineserver" ] && { printf '%s' "$p/files/bin/wineserver"; return 0; }
  for f in "$MIGAKI_RUNTIME_DIR"/proton/*/files/bin/wineserver \
           "$HOME"/.local/share/Steam/compatibilitytools.d/*/files/bin/wineserver \
           "$HOME"/.steam/steam/compatibilitytools.d/*/files/bin/wineserver \
           "$HOME"/.local/share/umu/*/files/bin/wineserver; do
    [ -x "$f" ] && { printf '%s' "$f"; return 0; }
  done
  command -v wineserver 2>/dev/null
}

# Resolve the rpgmaker-linux wrapper script (in-repo runtime first, then PATH).
ak_rpgmaker_bin() {
  local local_bin="$MIGAKI_RUNTIME_DIR/rpgmaker-linux/nwjs/nwjs/packagefiles/nwjsstart-cicpoffs.sh"
  if [ -x "$local_bin" ]; then
    printf '%s' "$local_bin"
    return 0
  fi
  command -v rpgmaker-linux 2>/dev/null
}

# Resolve the rpgmaker-linux wrapper's shared NW.js manifest (in-repo runtime
# first, then custom-path file, then upstream default).
ak_rpgmaker_template() {
  local tpl="$MIGAKI_RUNTIME_DIR/rpgmaker-linux/nwjs/nwjs/packagefiles/package.json"
  if [ -f "$tpl" ]; then
    printf '%s' "$tpl"
    return 0
  fi
  local mainfd=""
  if [ -r "$HOME/.config/defrpgmakerlinuxpath.txt" ]; then
    mainfd="$(head -n 1 "$HOME/.config/defrpgmakerlinuxpath.txt")"
    mainfd="${mainfd%/}"
  fi
  [ -n "$mainfd" ] || mainfd="$HOME/desktopapps"
  tpl="$mainfd/nwjs/nwjs/packagefiles/package.json"
  [ -f "$tpl" ] || ak_die "rpgmaker-linux manifest not found at $tpl (is rpgmaker-linux installed?)"
  printf '%s' "$tpl"
}

# Pick a file via zenity when no path was given (empty string = cancelled).
# $2 (optional): file-filter string, e.g. 'Windows executables | *.exe *.EXE'.
# Empty/missing $2 means no filter (all files selectable).
ak_pick_file() {
  local title="$1" pattern="$2"
  ak_need zenity
  if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    ak_die "no display for file picker; pass the path as an argument instead"
  fi
  if [ -n "$pattern" ]; then
    zenity --file-selection --title="$title" --file-filter="$pattern" 2>/dev/null || true
  else
    zenity --file-selection --title="$title" 2>/dev/null || true
  fi
}

# Pick a directory via zenity when none was given (empty string = cancelled).
ak_pick_dir() {
  local title="$1"
  ak_need zenity
  if [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    ak_die "no display for folder picker; pass --gamepath instead"
  fi
  zenity --file-selection --directory --title="$title" 2>/dev/null || true
}

# Resolve an isolated, unmutated NW.js binary for direct (nested/WebView2)
# RPG Maker MV/MZ launches. rpgmaker-linux mutates its own nwjs-v* directory
# with package.json and www/, so we seed a clean copy under runtime/nwjs/.
ak_nwjs_clean_bin() {
  if [ -n "${MIGAKI_NWJS_BIN:-}" ] && [ -x "$MIGAKI_NWJS_BIN" ]; then
    printf '%s' "$MIGAKI_NWJS_BIN"
    return 0
  fi
  local src="" base d cand tpl
  for base in "$MIGAKI_RUNTIME_DIR/rpgmaker-linux/nwjs/nwjs/nwjs" \
              "$HOME/desktopapps/nwjs/nwjs/nwjs"; do
    [ -d "$base" ] || continue
    cand="$(ls -d "$base"/nwjs-v* 2>/dev/null | sort -V | tail -n 1 || true)"
    if [ -n "$cand" ] && [ -x "$cand/nw" ]; then
      src="$cand"
      break
    fi
  done
  if [ -z "$src" ]; then
    tpl="$(ak_rpgmaker_template 2>/dev/null || true)"
    if [ -n "$tpl" ]; then
      base="$(dirname "$tpl")/../nwjs"
      if [ -d "$base" ]; then
        cand="$(ls -d "$base"/nwjs-v* 2>/dev/null | sort -V | tail -n 1 || true)"
        if [ -n "$cand" ] && [ -x "$cand/nw" ]; then
          src="$cand"
        fi
      fi
    fi
  fi
  [ -n "$src" ] || return 1

  local target="$MIGAKI_RUNTIME_DIR/nwjs/nwjs-clean"
  local marker="$target/.migaki-nwjs-source"
  local cur_src=""
  if [ -f "$marker" ]; then
    IFS= read -r cur_src < "$marker" 2>/dev/null || cur_src=""
  fi
  if [ ! -x "$target/nw" ] || [ "$cur_src" != "$src" ]; then
    mkdir -p "$MIGAKI_RUNTIME_DIR/nwjs"
    local tmp="$target.tmp.$$"
    rm -rf "$tmp"
    mkdir -p "$tmp"
    local entry name
    for entry in "$src"/* "$src"/.[!.]* "$src"/..?*; do
      [ -e "$entry" ] || [ -L "$entry" ] || continue
      name="$(basename "$entry")"
      case "$name" in
        package.json|www|package.nw|case-mismatches.json|screenshot|.migaki-nwjs-source) continue ;;
      esac
      if ! cp -a --reflink=auto "$entry" "$tmp/" 2>/dev/null; then
        cp -a "$entry" "$tmp/" || { rm -rf "$tmp"; return 1; }
      fi
    done
    printf '%s\n' "$src" > "$tmp/.migaki-nwjs-source"
    rm -rf "$target"
    mv "$tmp" "$target"
  fi
  rm -rf "$target/package.json" "$target/www"
  [ -x "$target/nw" ] || return 1
  printf '%s' "$target/nw"
}

# Select VK_ICD_FILENAMES for RPG Maker / Chromium launches on X11 ozone.
ak_gpu_icd_env() {
  local gpu="${1:-auto}" _glx _icd _agpu
  case "$gpu" in
    nvidia|amd|intel)
      # Honor the pick: on a hybrid laptop the active output may hang off a GPU
      # other than the one X11/XWayland renders with (here HDMI is on the dGPU
      # while the compositor is on the iGPU), and both can present. Only a manual
      # MIGAKI_FORCE_GPU forces the GLX/display vendor instead.
      _glx="$(ak_display_gpu_vendor || true)"
      if [ -n "${MIGAKI_FORCE_GPU:-}" ] && [ -n "$_glx" ] && [ "$_glx" != "$gpu" ]; then
        ak_log "MIGAKI_FORCE_GPU: using the display GPU ($_glx) instead of $gpu."
        gpu="$_glx"
      elif [ "$_glx" != "$gpu" ] && ! ak_connector_gpu_vendors | grep -qx "$gpu"; then
        ak_log "note: '$gpu' drives no active output and is not the X11 renderer (${_glx:-unknown})."
        ak_log "      launching on '$gpu' as requested; if the window can't present, switch"
        ak_log "      the pick, or set MIGAKI_FORCE_GPU=1 to force ${_glx:-the display GPU}."
      fi
      if _icd="$(ak_icd_file "$gpu")"; then
        export VK_ICD_FILENAMES="$_icd"
      else
        ak_log "warning: no $gpu Vulkan ICD found; using the loader default"
        unset VK_ICD_FILENAMES
      fi
      ;;
    auto)
      # Prefer the GPU that owns the active output, not the boot/loader default.
      if _agpu="$(ak_output_gpu_vendor)" && _icd="$(ak_icd_file "$_agpu")"; then
        ak_log "auto GPU: $_agpu (owns the active output)"
        export VK_ICD_FILENAMES="$_icd"
      else
        unset VK_ICD_FILENAMES
      fi
      ;;
    *) ak_die "--gpu needs nvidia, amd, intel or auto" ;;
  esac
}

# Wrapper-template patch/restore (shared NW.js manifest used by rpgmaker-linux).
# Stored in a user-owned cache dir (never world-writable /tmp) and guarded so a
# crashed previous run cannot overwrite the clean backup with a patched copy.
MIGAKI_TEMPLATE="${MIGAKI_TEMPLATE:-}"
MIGAKI_TEMPLATE_BACKUP="$HOME/.cache/migaki/rpg-template-package.json.bak"

ak_template_path() {
  if [ -z "$MIGAKI_TEMPLATE" ]; then
    MIGAKI_TEMPLATE="$(ak_rpgmaker_template)"
  fi
  printf '%s' "$MIGAKI_TEMPLATE"
}

ak_template_patch() {
  local tpl
  tpl="$(ak_template_path)"
  ak_need python3
  mkdir -p "$(dirname "$MIGAKI_TEMPLATE_BACKUP")"
  if [ ! -f "$MIGAKI_TEMPLATE_BACKUP" ]; then
    cp "$tpl" "$MIGAKI_TEMPLATE_BACKUP"
  fi
  python3 - "$tpl" "$MIGAKI_TEMPLATE_BACKUP" <<'EOF'
import json, os, sys
p, backup_p = sys.argv[1], sys.argv[2]
src = backup_p if os.path.isfile(backup_p) else p
with open(src, encoding="utf-8") as f:
    d = json.load(f)
# Decouple WebGL (native ANGLE GL, avoids DmaBufImageSiblingVkLinux failures on
# 3D/MZ3D/Babylon.js titles) from Chromium's presentation swapchain (Vulkan
# compositor when shaders are enabled so vkBasalt hooks cleanly).
disable_vk = bool(os.environ.get("DISABLE_VKBASALT"))
if disable_vk:
    extra = " --use-gl=angle --use-angle=gl --ignore-gpu-blocklist"
else:
    extra = " --use-gl=angle --use-angle=gl --disable-gpu-sandbox --ignore-gpu-blocklist --enable-features=Vulkan"
cur = d.get("chromium-args", "")
if "--use-angle=" not in cur:
    d["chromium-args"] = (cur + extra).strip()
# Inside gamescope, match the NW.js window to the exact virtual display size
# (borderless); rpgmaker-migaki.sh then triggers DOM fullscreen (same as F4) so
# Chromium presents exact 1:1 WxH pixels instead of clamping to (W-1)x(H-1).
gs_res = os.environ.get("MIGAKI_GAMESCOPE_RENDER", "").strip().lower()
if "x" in gs_res:
    try:
        w, h = (int(x) for x in gs_res.split("x", 1))
        if w > 0 and h > 0:
            win = d.setdefault("window", {})
            win["width"] = w
            win["height"] = h
            win["frame"] = False
            win["resizable"] = False
    except ValueError:
        pass
tmp = p + ".migaki.tmp"
with open(tmp, "w") as f:
    json.dump(d, f, indent=2)
os.replace(tmp, p)
EOF
}

ak_template_restore() {
  if [ -f "$MIGAKI_TEMPLATE_BACKUP" ]; then
    local tpl
    tpl="$(ak_template_path)"
    cp "$MIGAKI_TEMPLATE_BACKUP" "$tpl"
    rm -f "$MIGAKI_TEMPLATE_BACKUP"
  fi
}

# MangoHud fps limit (+optional overlay, limiter method, and present mode).
# FPS: positive number, vsync, or off. HUD: 1 = show overlay, 0 = silent (no_display).
# EXTRA: additional MANGOHUD_CONFIG tokens (comma separated, e.g.
#        "position=top-right,font_size=28"); the GUI composes these per game.
# METHOD: auto | dxvk | late | early (applies fps_limit_method=early|late).
# PRESENT: auto | fifo | mailbox | fifo_relaxed | immediate.
ak_mangohud_env() {
  local fps="${1:-off}" hud="${2:-0}" extra="${3:-}" fps_method="${4:-auto}" present_mode="${5:-auto}"
  case "$fps_method" in
    ""|auto|dxvk|late|early) ;;
    *) ak_die "--fps-method needs auto, dxvk, late, or early" ;;
  esac
  case "$present_mode" in
    ""|auto|fifo|mailbox|fifo_relaxed|immediate) ;;
    *) ak_die "--present-mode needs auto, fifo, mailbox, fifo_relaxed, or immediate" ;;
  esac
  if [ "$fps" = "off" ] && [ "$hud" = "0" ] && { [ -z "$present_mode" ] || [ "$present_mode" = "auto" ]; }; then
    return 0
  fi
  local cfg=""
  if [ "$fps" = "vsync" ] && [ "$present_mode" != "immediate" ]; then
    cfg="vsync=3,gl_vsync=1"
    export __GL_SYNC_TO_VBLANK=1
    export vblank_mode=3
  elif [ "$fps" = "vsync" ]; then
    :
  elif [ "$fps" != "off" ]; then
    [[ "$fps" =~ ^[1-9][0-9]*$ ]] || ak_die "--fps needs a positive number, vsync, or off"
    cfg="fps_limit=$fps"
    if [ "$fps_method" = "early" ] || [ "$fps_method" = "late" ]; then
      cfg="${cfg},fps_limit_method=$fps_method"
    fi
  fi
  case "$present_mode" in
    fifo)
      cfg="${cfg:+$cfg,}vulkan_present_mode=fifo,gl_vsync=1" ;;
    mailbox|fifo_relaxed)
      cfg="${cfg:+$cfg,}vulkan_present_mode=$present_mode" ;;
    immediate)
      cfg="${cfg:+$cfg,}vulkan_present_mode=immediate,gl_vsync=0" ;;
  esac
  if [ -n "$extra" ]; then
    # One MANGOHUD_CONFIG line only: drop newlines and stray separators.
    extra="$(printf '%s' "$extra" | tr -d '\n\r' | sed 's/^,*//; s/,*$//')"
    cfg="${cfg:+$cfg,}$extra"
  fi
  if [ "$hud" = "0" ]; then
    cfg="${cfg:+$cfg,}no_display"
  fi
  cfg="${cfg#,}"
  export MANGOHUD=1
  export MANGOHUD_CONFIG="$cfg"
}

# Locate a Vulkan ICD manifest by vendor. File names differ across distros
# (nvidia_icd.json, 10_nvidia.json, radeon_icd.x86_64.json, intel_icd.*), so
# glob instead of hardcoding. Prints the path, or nothing when absent.
ak_icd_file() { # nvidia|amd|intel
  local vendor="$1" d f
  case "$vendor" in nvidia|amd|intel) ;; *) return 1 ;; esac
  for d in /usr/share/vulkan/icd.d /usr/local/share/vulkan/icd.d \
           /etc/vulkan/icd.d "$HOME/.local/share/vulkan/icd.d"; do
    [ -d "$d" ] || continue
    case "$vendor" in
      nvidia)
        for f in "$d"/*nvidia*icd*.json; do
          [ -f "$f" ] && { printf '%s' "$f"; return 0; }
        done ;;
      amd)
        for f in "$d"/*radeon*icd*.json "$d"/*amd*icd*.json; do
          [ -f "$f" ] && { printf '%s' "$f"; return 0; }
        done ;;
      intel)
        for f in "$d"/*intel*icd*.json; do
          [ -f "$f" ] && { printf '%s' "$f"; return 0; }
        done ;;
    esac
  done
  return 1
}

# Zink (OpenGL-on-Vulkan) env so vkBasalt can hook GL-only games.
# GPU select: nvidia | amd | intel | auto (the GPU owning the active output).
ak_zink_env() {
  local gpu="${1:-auto}" icd auto_gpu
  case "$gpu" in
    nvidia|amd|intel)
      if icd="$(ak_icd_file "$gpu")"; then
        export VK_ICD_FILENAMES="$icd"
      else
        ak_log "warning: no $gpu Vulkan ICD found; using the loader default"
        unset VK_ICD_FILENAMES
      fi
      ;;
    auto)
      # Prefer the GPU that drives the active output (on a hybrid laptop the
      # monitor may hang off the dGPU while the compositor renders on the iGPU).
      if auto_gpu="$(ak_output_gpu_vendor)" && icd="$(ak_icd_file "$auto_gpu")"; then
        export VK_ICD_FILENAMES="$icd"
      else
        unset VK_ICD_FILENAMES
      fi
      ;;
    *) ak_die "unknown GPU '$gpu' (expected nvidia, amd, intel or auto)" ;;
  esac
  export __GLX_VENDOR_LIBRARY_NAME=mesa
  export MESA_LOADER_DRIVER_OVERRIDE=zink
  export GALLIUM_DRIVER=zink
}

# Helper .exe names that are never the game itself (launchers, crash
# handlers, redist installers). Used by engine detection and exe picking.
ak_helper_exe() {
  case "$(basename "$1" | tr '[:upper:]' '[:lower:]')" in
    unitycrashhandler*|notification_helper*|nwjc*|payload*|*uninstall*|\
    vcredist*|dxsetup*|dotnetfx*|crashpad_handler*|crash_reporter*|*setup*)
      return 0 ;;
  esac
  return 1
}

# Pick the main executable from a game dir: Game.exe, then <dirname>.exe,
# then the single remaining non-helper exe. Prints path or nothing.
ak_main_exe() {
  local dir="$1" f base
  for f in "$dir"/Game.exe "$dir"/GAME.EXE; do
    [ -f "$f" ] && { printf '%s' "$f"; return 0; }
  done
  base="$(basename "$dir")"
  for f in "$dir/$base.exe" "$dir/$base.EXE"; do
    [ -f "$f" ] && { printf '%s' "$f"; return 0; }
  done
  local cands="" n=0
  for f in "$dir"/*.exe "$dir"/*.EXE; do
    [ -f "$f" ] || continue
    ak_helper_exe "$f" && continue
    cands="$f"; n=$((n + 1))
  done
  [ "$n" = "1" ] && printf '%s' "$cands"
  return 0
}

# Game/engine detection — thin wrappers around core/detect.py (single source of
# truth shared with the GUI). Output formats match the historical Bash helpers.
ak_detect_engine() {
  local target="${1:-}" out
  if [ -z "$target" ] || { [ ! -f "$target" ] && [ ! -d "$target" ]; }; then
    printf 'unknown|ask|low|%s|no such path' "$target"
    return 0
  fi
  out="$(env PYTHONPATH="$MIGAKI_ROOT" python3 -m core detect "$target" 2>/dev/null || true)"
  if [ -n "$out" ]; then
    printf '%s' "$out"
  else
    printf 'unknown|ask|low|%s|no such path' "$target"
  fi
}

ak_is_windows_pe() {
  local magic
  [ -f "${1:-}" ] || return 1
  magic="$(head -c 2 "$1" 2>/dev/null | od -An -tx1 | tr -d ' \n')"
  [ "$magic" = "4d5a" ]
}

ak_renpy_launcher() {
  env PYTHONPATH="$MIGAKI_ROOT" python3 - "$1" <<'PY'
import sys
from core import detect
p = detect.renpy_launcher(sys.argv[1])
if p:
    print(p)
else:
    raise SystemExit(1)
PY
}

ak_launch_target() {
  env PYTHONPATH="$MIGAKI_ROOT" python3 - "$1" <<'PY'
import sys
from core import detect
sys.stdout.write(detect.launch_target(sys.argv[1]))
PY
}

ak_reconcile() {
  local path="${1:-}" runner="${2:-}" out
  out="$(env PYTHONPATH="$MIGAKI_ROOT" python3 -m core reconcile "$path" "$runner" 2>/dev/null || true)"
  if [ -n "$out" ]; then
    printf '%s' "$out"
  else
    printf '%s|%s|warn|Could not reconcile path.' "$runner" "$path"
  fi
}
