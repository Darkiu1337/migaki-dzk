#!/bin/bash
# gamescope-migaki.sh — run a game under gamescope with a 2x neural upscale filter.
#
# Usage: gamescope-migaki.sh [options] [--] <command ...>
#
# Options:
#   --filter NAME      upscale filter (default: cunny)
#                      CuNNy models: cunny (4x16-NVL), cunny-4x12, cunny-4x24,
#                      cunny-8x32; 3D/CGI neural: fsrcnnx-8, fsrcnnx-16,
#                      anime4k-3d, anime4k-3d-aa, artcnn-c4f16, artcnn-c4f16-ds,
#                      artcnn-c4f32-ds; gamescope's own: anime4k, fsr, nis,
#                      linear, nearest, pixel
#   --render WxH       resolution the game renders at (default: the game's
#                      upscale profile, else 960x720)
#   --output WxH       fullscreen resolution presented (default: the game's
#                      upscale profile, else 1920x1080)
#   --gameid ID        use the game's upscale profile for the render/output
#                      pair and record what the run observed back into it
#   --probe            measure the game instead of scaling it: the virtual mode
#                      and the output both become the monitor size and --render
#                      is ignored, so the game picks its own resolution
#   --log FILE         where to tee gamescope's output (default with --gameid:
#                      ~/.cache/migaki/upscale/<gameid>.log)
#   --gs-args "..."    extra gamescope arguments, space separated
#                      (e.g. "--force-grab-cursor"); MIGAKI_GAMESCOPE_ARGS is
#                      still honoured and applied first
#   --vk-device ID     Vulkan PCI vendor:device ID for compositing
#                      (default: $MIGAKI_VK_DEVICE; omitted when unset so
#                      gamescope selects the active GPU automatically)
#   --backend NAME     gamescope backend (default: sdl)
#   --restore          let the game runner apply its vkBasalt Restore chain
#                      (default: DISABLE_VKBASALT=1, CuNNy/Anime4K only)
#   --dry-run          print the gamescope command and the inner launcher, run nothing
#   --help             this text
#
# Environment:
#   MIGAKI_GAMESCOPE   gamescope binary (default: ~/.local/lib/migaki/gamescope/bin/gamescope,
#                      then a dev build in ~/gamescope-migaki/build/src)
#   MIGAKI_GAMESCOPE_LIB  extra directory with libXRes (default: $HOME/.local/libxres/lib)
#
# Limitations:
#   - X11/XWayland only: the SDL backend is used because the Wayland backend does
#     not present on Hyprland.
#   - 2x only. --render must be the resolution the game really renders at; the
#     filter works on the game window's buffer size, not on this number.
#   - The virtual screen exposes a single mode, equal to --render: a fullscreen
#     game cannot offer more than it, and lowering the base needs a restart with
#     a smaller --render.
#   - Do not resize the gamescope window: the upscale path is rebuilt on size
#     changes and the intermediate buffers are not freed.
#   - The game's argv never reaches the gamescope command line, so the Migaki
#     runners' pgrep-based stray killer does not match the wrapper.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$SCRIPT_DIR")"
# The profile lives in core/, which needs the checkout on PYTHONPATH.
core_cmd() { env PYTHONPATH="$REPO" python3 -m core "$@"; }

FILTER="cunny"
RENDER=""
OUTPUT=""
REFRESH=""
VKDEV="${MIGAKI_VK_DEVICE:-}"
BACKEND="sdl"
RESTORE=0
DRYRUN=0
PROBE=0
GAMEID=""
LOGFILE=""
GSARGS=""
GS_EXTRA_ARGS=()
GSLIB="${MIGAKI_GAMESCOPE_LIB:-$HOME/.local/libxres/lib}"

usage() { sed -n '2,/^set -euo/p' "$0" | sed 's/^# \{0,1\}//; /^set -euo/d'; }

die() { echo "gamescope-migaki: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --filter)   FILTER="${2:?--filter needs a value}"; shift 2 ;;
    --render)   RENDER="${2:?--render needs WxH}"; shift 2 ;;
    --output)   OUTPUT="${2:?--output needs WxH}"; shift 2 ;;
    --refresh)  REFRESH="${2:?--refresh needs Hz}"; shift 2 ;;
    --gameid)   GAMEID="${2:?--gameid needs an id}"; shift 2 ;;
    --log)      LOGFILE="${2:?--log needs a file}"; shift 2 ;;
    --gs-args)  GSARGS="${2:?--gs-args needs a value}"; shift 2 ;;
    --gs-arg)   GS_EXTRA_ARGS+=("${2:?--gs-arg needs a value}"); shift 2 ;;
    --probe)    PROBE=1; shift ;;
    --vk-device) VKDEV="${2:?--vk-device needs an id}"; shift 2 ;;
    --backend)  BACKEND="${2:?--backend needs a value}"; shift 2 ;;
    --restore)  RESTORE=1; shift ;;
    --dry-run)  DRYRUN=1; shift ;;
    --help|-h)  usage; exit 0 ;;
    --)         shift; break ;;
    *)          break ;;
  esac
done

[ $# -gt 0 ] || die "no game command given (use -- before the command)"

case "$FILTER" in
  cunny|cunny-4x12|cunny-4x16|cunny-4x24|cunny-8x32| \
  fsrcnnx-8|fsrcnnx-16|anime4k-3d|anime4k-3d-aa| \
  artcnn-c4f16|artcnn-c4f16-ds|artcnn-c4f32-ds| \
  anime4k|fsr|nis|linear|nearest|pixel) ;;
  *) die "unknown --filter '$FILTER' (cunny, cunny-4x12, cunny-4x16, cunny-4x24, cunny-8x32, fsrcnnx-8, fsrcnnx-16, anime4k-3d, anime4k-3d-aa, artcnn-c4f16, artcnn-c4f16-ds, artcnn-c4f32-ds, anime4k, fsr, nis, linear, nearest, pixel)" ;;
esac

# The in-repo runtime build first, then legacy ~/.local/lib/migaki, then dev checkout.
GS="${MIGAKI_GAMESCOPE:-}"
if [ -z "$GS" ]; then
  for cand in "$REPO/runtime/gamescope/bin/gamescope" \
              "$HOME/.local/lib/migaki/gamescope/bin/gamescope" \
              "$HOME/gamescope-migaki/build/src/gamescope"; do
    if [ -x "$cand" ]; then GS="$cand"; break; fi
  done
fi
[ -n "$GS" ] || die "gamescope with -F cunny not found: run gamescope/build.sh or install.sh"
[ -x "$GS" ] || die "gamescope not found at $GS (set MIGAKI_GAMESCOPE)"
# gamescope spawns `gamescopereaper` by name (src/Utils/Process.cpp), so its
# own directory has to be on PATH.
export PATH="$(dirname "$GS"):$PATH"

# --probe measures what the game wants: a mode as large as the monitor, so the
# game's own window size is what reaches the filter.
_GS_SAFE_GID=""
if [ "$PROBE" = "1" ]; then
  mon="$(env PYTHONPATH="$REPO" python3 -c \
    'from core import upscale; print("%dx%d" % upscale.monitor_size())' 2>/dev/null || true)"
  [ -n "$mon" ] || mon="1920x1080"
  RENDER="$mon"
  OUTPUT="$mon"
elif [ -n "$GAMEID" ]; then
  _want_refresh=0
  [ -z "$REFRESH" ] && _want_refresh=1
  if _gs_meta="$(env PYTHONPATH="$REPO" python3 - "$GAMEID" "$_want_refresh" <<'PY' 2>/dev/null
import sys
from core import upscale
from core.library import sanitize_id
gid = sys.argv[1]
want_refresh = sys.argv[2] == "1"
prof = upscale.profile(gid)
hz = upscale.monitor_refresh() if want_refresh else 0
print(f"{prof['render']}\x1f{prof['output']}\x1f{hz}\x1f{sanitize_id(gid, 'game')}")
PY
)"; then
    IFS=$'\x1f' read -r prof_render prof_output prof_refresh _GS_SAFE_GID <<< "$_gs_meta"
    [ -n "$RENDER" ] || RENDER="$prof_render"
    [ -n "$OUTPUT" ] || OUTPUT="$prof_output"
    [ -z "$REFRESH" ] && [ "$_want_refresh" = "1" ] && REFRESH="$prof_refresh"
  else
    echo "gamescope-migaki: could not read the upscale profile for '$GAMEID'" >&2
  fi
  unset _gs_meta _want_refresh prof_render prof_output prof_refresh
fi

RENDER="${RENDER:-960x720}"
OUTPUT="${OUTPUT:-1920x1080}"

[[ "$RENDER" =~ ^[0-9]+x[0-9]+$ ]] || die "--render must be WxH"
[[ "$OUTPUT" =~ ^[0-9]+x[0-9]+$ ]] || die "--output must be WxH"
RW="${RENDER%x*}"; RH="${RENDER#*x}"
OW="${OUTPUT%x*}"; OH="${OUTPUT#*x}"

# The game command lives in a throwaway script so that the gamescope argv holds
# no game name and no game path. Export MIGAKI_GAMESCOPE_RENDER so runners like
# rpgmaker-migaki.sh can open borderless at the exact virtual mode (no F4 needed).
inner="$(mktemp -t migaki-gs-inner-XXXXXX.sh)"
trap 'rm -f "$inner"' EXIT
{
  echo '#!/bin/bash'
  echo "rm -f \"\$0\""
  printf 'export MIGAKI_GAMESCOPE_RENDER=%q\n' "${RW}x${RH}"
  printf 'exec'
  printf ' %q' "$@"
  printf '\n'
} > "$inner"
chmod +x "$inner"

if [ "$RESTORE" = "1" ]; then
  unset DISABLE_VKBASALT
else
  export DISABLE_VKBASALT=1
fi

# The install ships its own libXRes copy (build.sh bundles it when the system
# has no xres.pc), so the packaged gamescope keeps working without that prefix.
gs_libdir=""
gs_root="$(cd "$(dirname "$GS")/.." 2>/dev/null && pwd || true)"
if [ -n "$gs_root" ] && [ -d "$gs_root/lib" ]; then gs_libdir="$gs_root/lib"; fi
if [ -n "$gs_libdir" ]; then
  export LD_LIBRARY_PATH="$gs_libdir:$GSLIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
else
  export LD_LIBRARY_PATH="$GSLIB${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
unset gs_libdir gs_root

# Optional extra gamescope arguments. Reject bare `--` tokens so user args
# cannot corrupt the separator before `"$inner"`.
extra=()
if [ -n "${MIGAKI_GAMESCOPE_ARGS:-}" ]; then
  read -r -a _env_extra <<< "$MIGAKI_GAMESCOPE_ARGS"
  for _tok in "${_env_extra[@]}"; do
    [ "$_tok" = "--" ] || extra+=("$_tok")
  done
  unset _env_extra _tok
fi
if [ -n "$GSARGS" ]; then
  read -r -a gs_extra <<< "$GSARGS"
  for _tok in "${gs_extra[@]}"; do
    [ "$_tok" = "--" ] || extra+=("$_tok")
  done
  unset gs_extra _tok
fi
for _tok in "${GS_EXTRA_ARGS[@]}"; do
  [ "$_tok" = "--" ] || extra+=("$_tok")
done
unset _tok

if [ -z "$REFRESH" ]; then
  REFRESH="$(env PYTHONPATH="$REPO" python3 -c \
    'from core import upscale; print(upscale.monitor_refresh())' 2>/dev/null || true)"
fi

gs_cmd=("$GS" --backend "$BACKEND" --fullscreen)
if [ -n "$VKDEV" ]; then
  gs_cmd+=(--prefer-vk-device "$VKDEV")
fi
if [[ "$REFRESH" =~ ^[0-9]+$ ]] && [ "$REFRESH" -ge 30 ]; then
  gs_cmd+=(-r "$REFRESH")
fi
gs_cmd+=(-w "$RW" -h "$RH" -W "$OW" -H "$OH" -F "$FILTER" "${extra[@]}" -- "$inner")

# A run with a game id keeps a log to read the filter's observation from.
if [ -z "$LOGFILE" ] && [ -n "$GAMEID" ]; then
  if [ -z "$_GS_SAFE_GID" ]; then
    _GS_SAFE_GID="$(env PYTHONPATH="$REPO" python3 - "$GAMEID" <<'PY'
import sys
from core.library import sanitize_id
print(sanitize_id(sys.argv[1], "game"))
PY
)"
  fi
  LOGFILE="${UPSCALE_LOG_DIR:-$HOME/.cache/migaki/upscale}/$_GS_SAFE_GID.log"
fi
unset _GS_SAFE_GID
if [ -n "$LOGFILE" ]; then
  mkdir -p "$(dirname "$LOGFILE")"
fi

if [ "$DRYRUN" = "1" ]; then
  echo "inner script: $inner"
  sed 's/^/  /' "$inner"
  echo "command:"
  printf '  %q' "${gs_cmd[@]}"
  printf '\n'
  if [ -n "$LOGFILE" ]; then echo "log: $LOGFILE"; fi
  rm -f "$inner"
  exit 0
fi

# Ctrl-C reaches the whole process group; the handler keeps this shell alive so
# the observation below is still recorded, then the child's status is returned.
trap ':' INT TERM
status=0
if [ -n "$LOGFILE" ]; then
  "${gs_cmd[@]}" 2>&1 | tee "$LOGFILE" || status=$?
else
  "${gs_cmd[@]}" || status=$?
fi
rm -f "$inner"

# Record what the run observed. The fork prints one MIGAKI_UPSCALE line per size
# change; its absence means the filter never engaged (the game already fills the
# output), which is itself the useful answer. Tiny helper windows (< 64x64,
# e.g. Wine's 1x1 dummy surface) are ignored so they never pollute upscale.json.
if [ -n "$GAMEID" ]; then
  saw_any=0
  valid_in=""
  valid_cnn=""
  valid_out=""
  if [ -n "$LOGFILE" ] && [ -f "$LOGFILE" ]; then
    # Not anchored to the line start: gamescope's stderr and the game's stdout
    # share one pipe, and a child that writes without a newline (mpv's progress
    # readout) leaves the observation mid-line. The last valid match is the
    # final state after any resize.
    while IFS= read -r line; do
      saw_any=1
      in_s="$(printf '%s\n' "$line" | sed -n 's/.*input=\([0-9][0-9]*x[0-9][0-9]*\).*/\1/p')"
      cnn_s="$(printf '%s\n' "$line" | sed -n 's/.*cnn=\([0-9][0-9]*x[0-9][0-9]*\).*/\1/p')"
      out_s="$(printf '%s\n' "$line" | sed -n 's/.*out=\([0-9][0-9]*x[0-9][0-9]*\).*/\1/p')"
      if [ -n "$in_s" ] && [ -n "$cnn_s" ] && [ -n "$out_s" ]; then
        in_w="${in_s%x*}"
        in_h="${in_s#*x}"
        if [ "$in_w" -ge 64 ] && [ "$in_h" -ge 64 ]; then
          valid_in="$in_s"
          valid_cnn="$cnn_s"
          valid_out="$out_s"
        fi
      fi
    done < <(grep -a 'MIGAKI_UPSCALE input=' "$LOGFILE" || true)
  fi
  # Only neural filters emit MIGAKI_UPSCALE telemetry; never wipe saved
  # observations on non-neural filters (fsr/nis/anime4k/pixel/linear/nearest)
  # or when gamescope exited with an error.
  _is_neural=0
  case "$FILTER" in
    cunny|cunny-4x12|cunny-4x16|cunny-4x24|cunny-8x32| \
    fsrcnnx-8|fsrcnnx-16|anime4k-3d|anime4k-3d-aa| \
    artcnn-c4f16|artcnn-c4f16-ds|artcnn-c4f32-ds) _is_neural=1 ;;
  esac
  if [ -n "$valid_in" ] && [ -n "$valid_cnn" ] && [ -n "$valid_out" ]; then
    core_cmd upscale-note --gid "$GAMEID" --input "$valid_in" --cnn "$valid_cnn" --out "$valid_out" || true
  elif [ "$saw_any" -eq 0 ] && [ "$status" -eq 0 ] && [ "$_is_neural" -eq 1 ]; then
    core_cmd upscale-note --gid "$GAMEID" || true
  fi
  unset _is_neural
fi

exit "$status"
