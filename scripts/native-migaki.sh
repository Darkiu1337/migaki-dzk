#!/bin/bash
# native-migaki.sh — run native Linux games (e.g. Ren'Py) with Anime4K Restore.
# Ren'Py and most native 2D titles render with OpenGL, which vkBasalt cannot
# hook directly. This script routes GL through Zink (OpenGL-on-Vulkan) so the
# game presents via a Vulkan swapchain that vkBasalt + Restore can process.
#
# Usage: native-migaki.sh [options] <executable> [args...]
#   With no executable given, a file picker opens (any file, not just .sh).
#   Ren'Py example: native-migaki.sh "/path/to/Game/Game.sh"
#
# Options:
#   --variant NAME                 Restore strength (S|M|L|Soft_S|Soft_M|Soft_L|VL|UL|Soft_VL|Soft_UL) or a
#                                  Clear 3D preset (Clear_Restore|Clear_Restore_AA|Clear_Restore_Vivid)
#   --gl zink|auto       zink = force translation+filter (default);
#                        auto = launch unfiltered if Zink misbehaves
#   --gpu nvidia|amd|intel|auto  Vulkan device under Zink (default: auto)
#   --fps N|vsync|off    MangoHud frame cap or VSync (default: off)
#   --fps-method M       auto|late|early (MangoHud fps_limit_method)
#   --present-mode M     auto|fifo|mailbox|fifo_relaxed|immediate (via MangoHud)
#   --hud                show MangoHud overlay (fps readout)
#   --hud-config OPTS    extra MangoHud options (comma separated, e.g. position=top-right)
#   --lang LOCALE        game locale, e.g. ja_JP.UTF-8 (empty = system default)
#   --dry-run            print the resolved launch command and exit
#   --help               this text
# Toggle filter off: DISABLE_VKBASALT=1 native-migaki.sh ...
# 64-bit titles only (matches our vkBasalt build).
set -e
_SRC="${BASH_SOURCE[0]}"
while [ -L "$_SRC" ]; do _SRC="$(readlink "$_SRC")"; case "$_SRC" in /*) :;; *) _SRC="$(dirname "${BASH_SOURCE[0]}")/$_SRC";; esac; done
SCRIPT_DIR="$(cd "$(dirname "$_SRC")" && pwd)"
unset _SRC
# shellcheck disable=SC1091
source "$SCRIPT_DIR/migaki-lib.sh"

usage() { sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; }

VARIANT="L"
GLMODE="zink"
GPU="auto"
FPS="off"
FPS_METHOD="auto"
PRESENT_MODE="auto"
HUD=0
HUD_CONFIG=""
LANG_SET=""
DRYRUN=0
EXE=""

while [ $# -gt 0 ]; do
  case "$1" in
    --variant) VARIANT="$(ak_variant "${2:?--variant needs a variant name}")"; shift 2 ;;
    --gl) GLMODE="$2"; shift 2 ;;
    --gpu) GPU="$2"; shift 2 ;;
    --fps) FPS="$2"; shift 2 ;;
    --fps-method) FPS_METHOD="${2:?--fps-method needs auto, late, or early}"; shift 2 ;;
    --present-mode) PRESENT_MODE="${2:?--present-mode needs auto, fifo, mailbox, fifo_relaxed, or immediate}"; shift 2 ;;
    --hud) HUD=1; shift ;;
    --hud-config) HUD_CONFIG="$2"; shift 2 ;;
    --lang) LANG_SET="$2"; shift 2 ;;
    --dry-run) DRYRUN=1; shift ;;
    --help|-h) usage; exit 0 ;;
    --) shift; break ;;
    -*) if [ -n "$EXE" ]; then break; else ak_die "unknown option: $1 (see --help)"; fi ;;
    *) if [ -z "$EXE" ]; then EXE="$1"; shift; else break; fi ;;
  esac
done
ARGS=("$@")

if [ -z "$EXE" ]; then
  EXE="$(ak_pick_file 'Select game executable' '')"
  [ -n "$EXE" ] || ak_die "no game selected"
fi
[ -e "$EXE" ] || ak_die "game not found: $EXE"
# Resolve the real launch target: a Ren'Py distro handed to us as a Windows
# .exe (or as its folder) becomes the Linux .sh launcher.
if _tgt="$(ak_launch_target "$EXE")" && [ -n "$_tgt" ] && [ "$_tgt" != "$EXE" ]; then
  ak_log "resolved launch target: $_tgt"
  EXE="$_tgt"
fi
unset _tgt
[ -f "$EXE" ] || ak_die "not a runnable file: $EXE"
[ -x "$EXE" ] || ak_log "warning: '$EXE' is not marked executable, trying anyway"
case "$GLMODE" in
  zink|auto) ;;
  *) ak_die "--gl needs zink or auto" ;;
esac

if [ "$GLMODE" = "zink" ]; then
  if [ -n "${DISABLE_VKBASALT:-}" ]; then
    [ "$DRYRUN" = "1" ] || ak_log "gl: shaders disabled — skipping Zink (using native OpenGL)"
    GLMODE="auto"
  else
    ak_zink_env "$GPU"
  fi
fi
if [ -n "$LANG_SET" ]; then
  export LANG="$LANG_SET"
  if ! locale -a 2>/dev/null | grep -qi "^${LANG_SET%%.*}"; then
    ak_log "warning: locale $LANG_SET not generated on this system; if text looks wrong, add it to /etc/locale.gen and run: sudo locale-gen"
  fi
fi
ak_vkbasalt_env "$VARIANT"
ak_mangohud_env "$FPS" "$HUD" "$HUD_CONFIG" "$FPS_METHOD" "$PRESENT_MODE"

if [ "$DRYRUN" = "1" ]; then
  echo "filter=$VARIANT gl=$GLMODE gpu=$GPU fps=$FPS hud=$HUD lang=${LANG_SET:-system}"
  printf '%q' "$EXE"
  if [ "${#ARGS[@]}" -gt 0 ]; then
    printf ' %q' "${ARGS[@]}"
  fi
  echo
  exit 0
fi

# A Windows binary can never exec here; fail with guidance, not "Exec format
# error" from the kernel (which confused a native-runner-on-a-.exe pick).
if ak_is_windows_pe "$EXE"; then
  ak_die "'$(basename "$EXE")' is a Windows executable — the native runner only runs Linux binaries. Pick the game's .sh launcher, or use the proton runner."
fi
# Trace only on request (it floods the GUI run log otherwise).
[ "${MIGAKI_DEBUG:-0}" = "1" ] && set -x
# Relaunch means takeover: clear surviving processes of this same game first.
# A Ren'Py .sh re-execs the same-stem engine binary under lib/<platform>/, so
# match the game directory as well (never a bare basename shared by games).
_EXE_DIR="$(dirname "$EXE")"
_EXE_ABS_DIR="$(cd "$_EXE_DIR" 2>/dev/null && pwd -P || true)"
_STRAY_TOKENS=("$EXE")
if [ -n "$_EXE_ABS_DIR" ] && [ "$_EXE_ABS_DIR" != "$_EXE_DIR" ]; then
  _STRAY_TOKENS+=("$_EXE_ABS_DIR/$(basename "$EXE")")
fi
case "$EXE" in
  *.sh) [ -n "$_EXE_ABS_DIR" ] && _STRAY_TOKENS+=("$_EXE_ABS_DIR") ;;
esac
ak_kill_strays_multi "${_STRAY_TOKENS[@]}"
unset _EXE_DIR _EXE_ABS_DIR _STRAY_TOKENS
exec "$EXE" "${ARGS[@]}"
