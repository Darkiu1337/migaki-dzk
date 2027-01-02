#!/bin/bash
# proton-migaki.sh — run any Windows game under Proton + Anime4K Restore (vkBasalt).
# The filter engages for Vulkan-rendered games: DXVK (D3D9/10/11), VKD3D (D3D12),
# native Vulkan. OpenGL/software titles launch fine but stay unfiltered.
#
# Usage: proton-migaki.sh [options] <game.exe> [game args...]
#   With no exe given, a file picker opens.
#
# Options:
#   --variant NAME                       Restore strength (S|M|L|Soft_S|Soft_M|Soft_L|VL|UL|Soft_VL|Soft_UL)
#                                        or a Clear 3D preset (Clear_Restore|Clear_Restore_AA|Clear_Restore_Vivid)
#   --fps N|vsync|off    DXVK/MangoHud frame cap or VSync (default: off)
#   --fps-method M       auto|dxvk|late|early (early/late switch capping to MangoHud)
#   --present-mode M     auto|fifo|mailbox|fifo_relaxed|immediate (via MangoHud)
#   --dxvk-af off|4|8|16 force DXVK anisotropic filtering (d3d9/d3d11 samplerAnisotropy)
#   --prefix DIR         Wine prefix (default: shared project prefix, see --prefix-mode)
#   --prefix-mode shared|game  shared ~/.local/share/migaki/prefixes/default
#                        versus per-game prefixes/<gameid> (default: shared)
#   --proton NAME        Proton runner name/path; "umu" forces the umu-managed
#                        UMU-Proton (default: config `proton`, else UMU-Proton)
#   --no-wow64           old WoW64 (default new WoW64: 32-bit D3D9 filters
#                        through the 64-bit layer; wine≥11/Proton; docs/limits.md)
#   --wayland            use Proton's native Wayland driver (PROTON_ENABLE_WAYLAND=1;
#                        default off; ignored inside gamescope)
#   --no-wayland         force X11/XWayland even when config sets wayland=1
#   --gameid ID          umu GAMEID (default: derived from exe name)
#   --dxvk-device NAME|auto   force DXVK onto a GPU (substring, e.g. "NVIDIA GeForce GTX 1650");
#                        default: discrete GPU when detectable ("auto" forces the loader default)
#   --vkd3d-device N     force VKD3D onto Vulkan device index N
#   --lang LOCALE        game locale, e.g. ja_JP.UTF-8 (some VNs require Japanese;
#                        empty = system default). Sets both HOST_LC_ALL and LANG:
#                        Proton 10+ starts Wine with LC_ALL=C, which would
#                        otherwise override LANG silently.
#   --hud                show MangoHud overlay (fps readout; frame cap stays DXVK)
#   --hud-config OPTS    extra MangoHud options (comma separated, e.g. position=top-right)
#   --renpy-renderer R   override RENPY_RENDERER (e.g. angle2, gl2; default: auto)
#   --dry-run            print the resolved launch command and exit
#   --help               this text
# Toggle filter off: DISABLE_VKBASALT=1 proton-migaki.sh ...
set -e
_SRC="${BASH_SOURCE[0]}"
while [ -L "$_SRC" ]; do _SRC="$(readlink "$_SRC")"; case "$_SRC" in /*) :;; *) _SRC="$(dirname "${BASH_SOURCE[0]}")/$_SRC";; esac; done
SCRIPT_DIR="$(cd "$(dirname "$_SRC")" && pwd)"
unset _SRC
# shellcheck disable=SC1091
source "$SCRIPT_DIR/migaki-lib.sh"

usage() { sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; }

VARIANT="L"
FPS="off"
FPS_METHOD="auto"
PRESENT_MODE="auto"
HUD=0
HUD_CONFIG=""
PREFIX_FLAG=""
PROTON_FLAG=""
WOW64_FLAG=""
WOW64="1"
WAYLAND_FLAG=""
WAYLAND="0"
PMODE="shared"
PROTON=""
GAMEID=""
DXVK_DEV=""
DXVK_AF=""
VKD3D_DEV=""
LANG_SET=""
RENPY_RENDERER_FLAG=""
DRYRUN=0
EXE=""

while [ $# -gt 0 ]; do
  case "$1" in
    --variant) VARIANT="$(ak_variant "${2:?--variant needs a variant name}")"; shift 2 ;;
    --fps) FPS="${2:?--fps needs a positive number, vsync, or off}"; shift 2 ;;
    --fps-method) FPS_METHOD="${2:?--fps-method needs auto, dxvk, late, or early}"; shift 2 ;;
    --present-mode) PRESENT_MODE="${2:?--present-mode needs auto, fifo, mailbox, fifo_relaxed, or immediate}"; shift 2 ;;
    --hud) HUD=1; shift ;;
    --hud-config) HUD_CONFIG="$2"; shift 2 ;;
    --prefix) PREFIX_FLAG="$2"; shift 2 ;;
    --prefix-mode) PMODE="$2"; shift 2 ;;
    --proton) PROTON_FLAG="$2"; shift 2 ;;
    --wow64) WOW64_FLAG=1; shift ;;
    --no-wow64) WOW64_FLAG=0; shift ;;
    --wayland) WAYLAND_FLAG=1; shift ;;
    --no-wayland) WAYLAND_FLAG=0; shift ;;
    --gameid) GAMEID="$2"; shift 2 ;;
    --dxvk-device) DXVK_DEV="$2"; shift 2 ;;
    --dxvk-af) DXVK_AF="${2:?--dxvk-af needs off, 4, 8, or 16}"; shift 2 ;;
    --vkd3d-device) VKD3D_DEV="$2"; shift 2 ;;
    --lang) LANG_SET="$2"; shift 2 ;;
    --renpy-renderer) RENPY_RENDERER_FLAG="$2"; shift 2 ;;
    --dry-run) DRYRUN=1; shift ;;
    --help|-h) usage; exit 0 ;;
    --) shift; break ;;
    -*) if [ -n "$EXE" ]; then break; else ak_die "unknown option: $1 (see --help)"; fi ;;
    *) if [ -z "$EXE" ]; then EXE="$1"; shift; else break; fi ;;
  esac
done
# remaining args after the exe are passed to the game
GAME_ARGS=("$@")

if [ -z "$EXE" ]; then
  EXE="$(ak_pick_file 'Select Windows game executable' 'Windows executables | *.exe *.EXE')"
  [ -n "$EXE" ] || ak_die "no game selected"
fi
[ -f "$EXE" ] || ak_die "game not found: $EXE"
case "$EXE" in
  *.exe|*.EXE) ;;
  *) ak_log "warning: '$EXE' does not look like a Windows executable, continuing anyway" ;;
esac
# Steam parity: game dir as cwd (relative-path titles need it) — resolve
# relative CLI paths before changing directory.
case "$EXE" in
  /*) : ;;
  *) EXE="$PWD/$EXE" ;;
esac
cd "$(dirname "$EXE")" || ak_die "cannot enter game dir: $(dirname "$EXE")"
ak_log "working directory: $PWD"
# NOTE: prefix existence is checked after resolution below (umu creates it).
UMU="$(command -v umu-run || true)"
[ -n "$UMU" ] || ak_die "umu-run not found on PATH (install umu-launcher; see requirements.md)"

if [ -z "$GAMEID" ]; then
  GAMEID="$(basename "$EXE" .exe)"
  GAMEID="$(basename "$GAMEID" .EXE)"
  GAMEID="$(printf '%s' "$GAMEID" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9' '-' | sed 's/^-//;s/-$//')"
  [ -n "$GAMEID" ] || GAMEID="game"
fi
# Preserve legacy isolated prefixes named after basename(exe) when prefixes/<gid> does not exist.
_EXE_SLUG="$(basename "$EXE" .exe)"
_EXE_SLUG="$(basename "$_EXE_SLUG" .EXE)"
_EXE_SLUG="$(printf '%s' "$_EXE_SLUG" | tr '[:upper:]' '[:lower:]' | tr -cs 'a-z0-9' '-' | sed 's/^-//;s/-$//')"

# Prefix: explicit flag > config > mode default (shared keeps one for all).
_CFG_PREFIX="$(ak_config_get prefix "")"
case "$_CFG_PREFIX" in
  "~") _CFG_PREFIX="$HOME" ;;
  "~/"*) _CFG_PREFIX="$HOME/${_CFG_PREFIX#\~/}" ;;
esac
if [ -n "$PREFIX_FLAG" ]; then
  PREFIX="$PREFIX_FLAG"
elif [ -n "$_CFG_PREFIX" ]; then
  PREFIX="$_CFG_PREFIX"
elif [ "$PMODE" = "game" ]; then
  _ISO_ID="$GAMEID"
  [ "$(printf '%s' "$_ISO_ID" | tr '[:upper:]' '[:lower:]')" = "default" ] && _ISO_ID="game-default"
  PREFIX="$MIGAKI_RUNTIME_DIR/prefixes/$_ISO_ID"
  if [ ! -d "$PREFIX" ] && [ -n "$_EXE_SLUG" ] && [ "$_EXE_SLUG" != "default" ] && [ -d "$MIGAKI_RUNTIME_DIR/prefixes/$_EXE_SLUG" ]; then
    PREFIX="$MIGAKI_RUNTIME_DIR/prefixes/$_EXE_SLUG"
  fi
  unset _ISO_ID
elif [ "$PMODE" = "shared" ]; then
  PREFIX="$MIGAKI_RUNTIME_DIR/prefixes/default"
else
  ak_die "--prefix-mode needs shared or game"
fi
unset _EXE_SLUG
if [ ! -d "$PREFIX" ]; then
  ak_log "prefix will be created on first launch: $PREFIX"
fi
# Proton: explicit flag > config file > umu-managed (unset = UMU-Proton auto).
# "--proton umu" forces the umu-managed UMU-Proton even when config names another.
case "$PROTON_FLAG" in
  umu|umu-managed|default) PROTON=""; unset PROTONPATH ;;
  "") PROTON="$(ak_config_get proton "")" ;;
  *) PROTON="$PROTON_FLAG" ;;
esac
# Resolve a path or bare build name to an absolute dir; otherwise fall back to
# umu-managed. A bare label would otherwise be exported as PROTONPATH and umu
# would fail to find Proton (game never boots).
if [ -n "$PROTON" ]; then
  _raw="$PROTON"
  if _resolved="$(ak_proton_resolve "$PROTON")"; then
    PROTON="$_resolved"
    [ "$PROTON" != "$_raw" ] && ak_log "proton: resolved '$_raw' -> '$PROTON'"
  else
    ak_log "warning: configured Proton '$_raw' not found — using umu-managed UMU-Proton"
    PROTON=""
    unset PROTONPATH
  fi
  unset _raw _resolved
fi
# WoW64: flag > config (default on) — docs/limits.md.
if [ -n "$WOW64_FLAG" ]; then WOW64="$WOW64_FLAG"; else WOW64="$(ak_config_get wow64 1)"; fi
# Native Wayland driver: flag > config (default off).
if [ -n "$WAYLAND_FLAG" ]; then WAYLAND="$WAYLAND_FLAG"; else WAYLAND="$(ak_config_get wayland 0)"; fi
# A selected Proton without new WoW64 support can't serve 32-bit titles: warn
# and fall back to the umu-managed UMU-Proton (docs/limits.md).
if [ "$WOW64" = "1" ] && [ -n "$PROTON" ] && ! ak_proton_wow64_capable "$PROTON"; then
  ak_log "warning: '$PROTON' has no new WoW64 support — falling back to umu-managed UMU-Proton"
  PROTON=""
  unset PROTONPATH
fi

export WINEPREFIX="$PREFIX"
[ -n "$PROTON" ] && export PROTONPATH="$PROTON"
export GAMEID
ak_wow64_env "$PREFIX" "$WOW64"
ak_wayland_env "$WAYLAND"
# Ren'Py: force ANGLE (DirectX) so it lands on DXVK (docs/limits.md);
# explicit --renpy-renderer or pre-set RENPY_RENDERER wins. Also handles exes
# nested under lib/<platform>/ (e.g. lib/py3-windows-x86_64/pythonw.exe).
if [ -n "$RENPY_RENDERER_FLAG" ] && [ "$RENPY_RENDERER_FLAG" != "auto" ]; then
  export RENPY_RENDERER="$RENPY_RENDERER_FLAG"
  ak_log "Ren'Py renderer override: RENPY_RENDERER=$RENPY_RENDERER"
elif [ -z "${RENPY_RENDERER:-}" ]; then
  _exe_dir="$(dirname "$EXE")"
  _exe_grand="$(dirname "$(dirname "$_exe_dir")")"
  if [ -d "$_exe_dir/renpy" ] || { [ "$(basename "$(dirname "$_exe_dir")")" = "lib" ] && [ -d "$_exe_grand/renpy" ]; }; then
    export RENPY_RENDERER="angle2"
    ak_log "Ren'Py game detected: forcing ANGLE renderer (RENPY_RENDERER=angle2)"
  fi
  unset _exe_dir _exe_grand
fi
[ -n "$VKD3D_DEV" ] && export VKD3D_VULKAN_DEVICE="$VKD3D_DEV"
# Device: flag > inherited env > discrete GPU > loader default (docs/limits.md).
if [ -n "$DXVK_DEV" ]; then
  if [ "$DXVK_DEV" = "auto" ]; then
    unset DXVK_FILTER_DEVICE_NAME
    ak_log "DXVK: loader-default GPU (explicit --dxvk-device auto)"
  else
    export DXVK_FILTER_DEVICE_NAME="$DXVK_DEV"
  fi
elif [ -n "${DXVK_FILTER_DEVICE_NAME:-}" ]; then
  ak_log "DXVK: keeping inherited device filter '$DXVK_FILTER_DEVICE_NAME'"
elif _AK_DGPU="$(ak_discrete_gpu_name)"; then
  export DXVK_FILTER_DEVICE_NAME="$_AK_DGPU"
  ak_log "DXVK: auto-selected discrete GPU '$_AK_DGPU' (override with --dxvk-device)"
else
  ak_log "DXVK: no discrete GPU detected, using loader default (override with --dxvk-device)"
fi
unset _AK_DGPU
if [ -n "$LANG_SET" ]; then
  ak_locale_env "$LANG_SET"
fi
case "$FPS_METHOD" in
  ""|auto|dxvk|late|early) ;;
  *) ak_die "--fps-method needs auto, dxvk, late, or early" ;;
esac
case "$PRESENT_MODE" in
  ""|auto|fifo|mailbox|fifo_relaxed|immediate) ;;
  *) ak_die "--present-mode needs auto, fifo, mailbox, fifo_relaxed, or immediate" ;;
esac
_dxvk_opts=()
_mh_fps="off"
if [ "$FPS" = "vsync" ]; then
  if [ "$PRESENT_MODE" != "immediate" ]; then
    _dxvk_opts+=("dxgi.syncInterval = 1" "d3d9.presentInterval = 1")
    export __GL_SYNC_TO_VBLANK=1
    export vblank_mode=3
    [ "$HUD" = "1" ] && _mh_fps="vsync"
  fi
elif [ "$FPS" != "off" ]; then
  [[ "$FPS" =~ ^[1-9][0-9]*$ ]] || ak_die "--fps needs a positive number, vsync, or off"
  if [ "$FPS_METHOD" = "late" ] || [ "$FPS_METHOD" = "early" ]; then
    _mh_fps="$FPS"
  else
    _dxvk_opts+=("dxgi.maxFrameRate = $FPS" "d3d9.maxFrameRate = $FPS")
  fi
fi
case "$DXVK_AF" in
  ""|off) ;;
  4|8|16)
    _dxvk_opts+=("d3d9.samplerAnisotropy = $DXVK_AF" "d3d11.samplerAnisotropy = $DXVK_AF")
    ak_log "DXVK: forcing ${DXVK_AF}x anisotropic filtering"
    ;;
  *) ak_die "--dxvk-af needs off, 4, 8, or 16" ;;
esac
if [ "${#_dxvk_opts[@]}" -gt 0 ]; then
  _dxvk_joined=""
  for _opt in "${_dxvk_opts[@]}"; do
    _dxvk_joined="${_dxvk_joined:+$_dxvk_joined; }$_opt"
  done
  export DXVK_CONFIG="${DXVK_CONFIG:+$DXVK_CONFIG; }$_dxvk_joined"
  unset _dxvk_joined _opt
fi
unset _dxvk_opts
if [ "$HUD" = "1" ] || [ "$_mh_fps" != "off" ] || { [ -n "$PRESENT_MODE" ] && [ "$PRESENT_MODE" != "auto" ]; }; then
  ak_mangohud_env "$_mh_fps" "$HUD" "$HUD_CONFIG" "$FPS_METHOD" "$PRESENT_MODE"
fi
unset _mh_fps
ak_vkbasalt_env "$VARIANT"

if [ "$DRYRUN" = "1" ]; then
  echo "WINEPREFIX=$PREFIX PROTONPATH=${PROTON:-umu-managed} GAMEID=$GAMEID"
  echo "filter=$VARIANT fps=$FPS fps_method=${FPS_METHOD:-auto} present=${PRESENT_MODE:-auto} af=${DXVK_AF:-off} hud=$HUD lang=${LANG_SET:-system} wow64=$([ "$WOW64" = "1" ] && echo on || echo off) wayland=$([ "${PROTON_ENABLE_WAYLAND:-0}" = "1" ] && echo on || echo off) dxvk=${DXVK_FILTER_DEVICE_NAME:-loader-default} cwd=$PWD"
  printf 'umu-run %q' "$EXE"
  if [ "${#GAME_ARGS[@]}" -gt 0 ]; then
    printf ' %q' "${GAME_ARGS[@]}"
  fi
  echo
  exit 0
fi

# Takeover: clear surviving processes of this game before relaunch.
ak_kill_strays "$EXE"

[ "${MIGAKI_DEBUG:-0}" = "1" ] && set -x
exec "$UMU" "$EXE" "${GAME_ARGS[@]}"
