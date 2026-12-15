#!/bin/bash
# rpgmaker-migaki.sh — run RPGMaker games with Anime4K Restore (vkBasalt) where possible.
#
# Usage: rpgmaker-migaki.sh [options] --gamepath DIR
#   With no --gamepath given, a folder picker opens.
#
# RPGMaker MV/MZ (Chromium-based) get the full treatment: the wrapper's NW.js
# manifest is temporarily patched with Vulkan backend flags (restored on exit),
# the game runs through X11 ozone on the selected GPU, and vkBasalt applies Restore.
#
# Other engines (XP/VX/VXAce, Tyrano, Godot, ...) cannot use this path
# (no Chromium/Vulkan presentation). The script prints the proton-migaki.sh
# equivalent (those titles usually run fine under Proton, where RGSS's D3D9
# goes through DXVK and stays hookable) and launches unfiltered unless
# --no-fallback is given.
#
# Options:
#   --gamepath DIR       game folder (or omit for picker)
#   --variant NAME                 Restore strength (S|M|L|Soft_S|Soft_M|Soft_L|VL|UL|Soft_VL|Soft_UL) or a
#                                  Clear 3D preset (Clear|Clear_Vivid|Clear_AA)
#   --gpu nvidia|amd|intel|auto  Vulkan device for game+filter (default: auto)
#   --fps N|vsync|off    MangoHud frame cap or VSync (default: off)
#   --hud                show MangoHud overlay (fps readout)
#   --hud-config OPTS    extra MangoHud options (comma separated, e.g. position=top-right)
#   --nwjsversion VER    pass through to rpgmaker-linux (e.g. 0.115.0)
#   --translate          live VN translation: inject the page hook (the NW.js
#                        normal build has no CDP) and start the :6677 relay;
#                        composes with the filter. --gameid ID names the game.
#   --stop               end this game's session (game + translation bridge +
#                        injected hook)
#   --no-fallback        for non-Chromium games: print guidance and exit 1
#   --dry-run            print the resolved launch command and exit
#   --help               this text
# Toggle filter off: DISABLE_VKBASALT=1 rpgmaker-migaki.sh ...
set -e
_SRC="${BASH_SOURCE[0]}"
while [ -L "$_SRC" ]; do _SRC="$(readlink "$_SRC")"; case "$_SRC" in /*) :;; *) _SRC="$(dirname "${BASH_SOURCE[0]}")/$_SRC";; esac; done
SCRIPT_DIR="$(cd "$(dirname "$_SRC")" && pwd)"
unset _SRC
# shellcheck disable=SC1091
source "$SCRIPT_DIR/migaki-lib.sh"

usage() { sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; }

VARIANT="L"
GAMEPATH=""
GPU="auto"
NWJSVER=""
NOFALLBACK=0
FPS="off"
HUD=0
HUD_CONFIG=""
DRYRUN=0
TRANSLATE=0
GAMEID=""
CMD_MODE="run"

while [ $# -gt 0 ]; do
  case "$1" in
    --gamepath) GAMEPATH="$2"; shift 2 ;;
    --variant) VARIANT="$(ak_variant "${2:?--variant needs a variant name}")"; shift 2 ;;
    --gpu) GPU="$2"; shift 2 ;;
    --nwjsversion) NWJSVER="$2"; shift 2 ;;
    --fps) FPS="$2"; shift 2 ;;
    --hud) HUD=1; shift ;;
    --hud-config) HUD_CONFIG="$2"; shift 2 ;;
    --translate) TRANSLATE=1; shift ;;
    --gameid) GAMEID="$2"; shift 2 ;;
    --stop) CMD_MODE="stop"; shift ;;
    --no-fallback) NOFALLBACK=1; shift ;;
    --dry-run) DRYRUN=1; shift ;;
    --help|-h) usage; exit 0 ;;
    -*) ak_die "unknown option: $1 (see --help)" ;;
    *) ak_die "unexpected argument: $1 (use --gamepath DIR)" ;;
  esac
done

if [ -z "$GAMEPATH" ]; then
  GAMEPATH="$(ak_pick_dir 'Select RPGMaker game folder')"
  [ -n "$GAMEPATH" ] || ak_die "no game selected"
fi
if [ -f "$GAMEPATH" ]; then
  ak_log "got a file, not a folder: using parent $(dirname "$GAMEPATH") as game root"
  GAMEPATH="$(dirname "$GAMEPATH")"
fi
[ -d "$GAMEPATH" ] || ak_die "game folder not found: $GAMEPATH"

# --- translation plumbing: injected page hook + native :6677 relay ----------
# The bundled NW.js is the normal build (no CDP), so we inject via the wrapper's
# plugins_autoload dir, which menu.js executes in the page. The page hook pushes
# tagged lines to the relay; the textbox consumes them like any other bridge.
TRANSLATE_DIR="$(dirname "$SCRIPT_DIR")/translate"
RPG_HOOK_SRC="$TRANSLATE_DIR/rpgmaker_hook.js"
RPG_AUTOLOAD=""; RPG_HOOK_DST=""; RPG_BRIDGE_PID=""

rpg_autoload_dir() {
  local tpl
  tpl="$(ak_rpgmaker_template)" || return 1
  printf '%s/jspatches/plugins_autoload' "$(dirname "$tpl")"
}
rpg_remove_hook() {
  local d
  d="$(rpg_autoload_dir 2>/dev/null || true)"
  if [ -n "$d" ]; then
    rm -f "$d/migaki_hook.js" "$d/migaki_gs_fullscreen.js"
  fi
  return 0
}
rpg_install_gs_fullscreen() {
  [ -n "${MIGAKI_GAMESCOPE_RENDER:-}" ] || return 0
  local d
  d="$(rpg_autoload_dir 2>/dev/null || true)"
  [ -n "$d" ] || return 0
  mkdir -p "$d"
  cat > "$d/migaki_gs_fullscreen.js" <<'JS'
// Temporary Migaki helper: enter DOM fullscreen (same as pressing F4) inside
// gamescope so NW.js/Chromium outputs exact 1:1 native pixels instead of (W-1)x(H-1).
(function () {
  var tries = 0;
  function enter() {
    if (document.fullscreenElement || document.webkitFullscreenElement) return;
    try {
      if (typeof Graphics !== "undefined" && typeof Graphics._requestFullScreen === "function") {
        Graphics._requestFullScreen();
        return;
      }
      if (document.body && document.body.webkitRequestFullScreen) {
        document.body.webkitRequestFullScreen();
        return;
      }
    } catch (e) {}
    if (++tries < 30) setTimeout(enter, 150);
  }
  if (document.readyState === "complete") setTimeout(enter, 200);
  else window.addEventListener("load", function () { setTimeout(enter, 200); }, { once: true });
})();
JS
}
rpg_stop_bridge() {
  # Match the relay by --gameid, falling back to --gamepath when the caller
  # stopped without an id (both are passed at launch).
  [ -n "$GAMEID" ] || [ -n "$GAMEPATH" ] || return 0
  local pat
  pat="$(python3 - "$GAMEID" "$GAMEPATH" <<'PY'
import re, sys
gid, gp = sys.argv[1], sys.argv[2]
def esc(s):
    return re.sub(r"([.^$*+?{}\[\]\\|()])", r"\\\1", s)
if gid:
    key, val = "--gameid", gid
elif gp:
    key, val = "--gamepath", gp
else:
    raise SystemExit(0)
print(r"[r]pgmaker_bridge\.py.*" + key + r"[ =]" + esc(val)
      + r"""($|[[:space:]"'])""")
PY
)"
  [ -n "$pat" ] || return 0
  pkill -f "$pat" 2>/dev/null || true
  sleep 0.2
  if pgrep -f "$pat" >/dev/null 2>&1; then
    pkill -9 -f "$pat" 2>/dev/null || true
    sleep 0.2
  fi
  local rc
  if pgrep -f "$pat" >/dev/null 2>&1; then
    rc=0
  else
    rc=$?
  fi
  [ "$rc" -eq 1 ] || return 1
  return 0
}
rpg_translate_start() {
  RPG_AUTOLOAD="$(rpg_autoload_dir)" || return 1
  RPG_HOOK_DST="$RPG_AUTOLOAD/migaki_hook.js"
  [ -f "$RPG_HOOK_SRC" ] || ak_die "translation hook missing: $RPG_HOOK_SRC"
  mkdir -p "$RPG_AUTOLOAD"
  local _tok
  _tok="$(env PYTHONPATH="$(dirname "$TRANSLATE_DIR")" python3 - "$TRANSLATE_DIR" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from ws_bridge import ensure_bridge_token
print(ensure_bridge_token())
PY
)"
  python3 - "$RPG_HOOK_SRC" "$RPG_HOOK_DST" "$_tok" <<'PY'
import os, sys, tempfile
src, dst, tok = sys.argv[1], sys.argv[2], sys.argv[3]
with open(src, encoding="utf-8") as f:
    t = f.read()
t = t.replace("__MIGAKI_BRIDGE_TOKEN__", tok)
parent = os.path.dirname(os.path.abspath(dst))
os.makedirs(parent, exist_ok=True)
fd, tmp = tempfile.mkstemp(
    prefix=os.path.basename(dst) + ".", suffix=".tmp", dir=parent)
try:
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(t)
    os.replace(tmp, dst)
except BaseException:
    try:
        os.unlink(tmp)
    except OSError:
        pass
    raise
PY
  unset _tok
  rpg_stop_bridge   # never two relays on :6677
  mkdir -p "$HOME/.cache/migaki"
  nohup python3 "$TRANSLATE_DIR/rpgmaker_bridge.py" --port 6677 \
        --gameid "$GAMEID" --gamepath "$GAMEPATH" \
        >>"$HOME/.cache/migaki/rpgmaker-bridge.log" 2>&1 &
  RPG_BRIDGE_PID=$!
  ak_log "translation: hook installed, bridge on :6677 (pid $RPG_BRIDGE_PID)"
}
rpg_translate_cleanup() {
  [ -n "$RPG_HOOK_DST" ] && rm -f "$RPG_HOOK_DST"
  [ -n "$RPG_BRIDGE_PID" ] && kill "$RPG_BRIDGE_PID" 2>/dev/null || true
  RPG_BRIDGE_PID=""
}

if [ "$CMD_MODE" = "stop" ]; then
  ak_kill_strays "$GAMEPATH"
  rpg_stop_bridge || ak_die "stop: rpgmaker bridge still running"
  rpg_remove_hook
  remaining="$(env PYTHONPATH="$MIGAKI_ROOT" python3 - "$GAMEPATH" "$GAMEID" <<'PY'
import sys
from core import process
print(" ".join(str(p) for p in process.session_stray_pids(
    sys.argv[1], gameid=sys.argv[2])))
PY
)"
  [ -z "$remaining" ] || ak_die "stop: processes remain: $remaining"
  ak_log "stop: rpgmaker session ended"
  exit 0
fi

# rpgmaker-linux launches every game from its shared NW.js manifest
# (packagefiles/package.json), so only the presence of a root package.json
# matters for MV/MZ sniffing. Create a minimal one when a repack lacks it;
# existing manifests are never rewritten.
if [ ! -f "$GAMEPATH/package.json" ]; then
  env PYTHONPATH="$MIGAKI_ROOT" python3 -m core rpgmaker-ensure-package \
    --path "$GAMEPATH" >/dev/null 2>&1 || true
fi
RPG_BIN="$(ak_rpgmaker_bin)" || ak_die "rpgmaker-linux not found (run ./install.sh)"
ak_mangohud_env "$FPS" "$HUD" "$HUD_CONFIG"

# A hook left behind by a crash must not load into an unrelated game.
rpg_remove_hook

# Engine sniff via the shared detector (MV/MZ incl. www/ depth normalization).
_DETECT="$(ak_detect_engine "$GAMEPATH")"
ENGINE="${_DETECT%%|*}"; _rest="${_DETECT#*|}"
_RUNNER="${_rest%%|*}"; _rest="${_rest#*|}"
_CONF="${_rest%%|*}"; _rest="${_rest#*|}"
GAMEPATH="${_rest%%|*}"; DETAIL="${_rest#*|}"
unset _DETECT _rest _RUNNER _CONF
ak_log "engine: $ENGINE — $DETAIL"
if [ "$ENGINE" != "rpgmaker-mv" ]; then
  EXE_CANDIDATE="$(find "$GAMEPATH" -maxdepth 1 -iname 'Game.exe' | head -n 1)"
  ak_log "not an MV/MZ (Chromium) game: vkBasalt filtering is not possible here."
  ak_log "(if you picked a www/ subfolder, try its parent folder instead.)"
  if [ "$TRANSLATE" = "1" ]; then
    ak_log "warning: translation needs a Chromium (MV/MZ) title; launching untranslated."
  fi
  if [ -n "$EXE_CANDIDATE" ]; then
    ak_log "this title usually runs fine under Proton instead, try:"
    ak_log "  proton-migaki.sh \"$EXE_CANDIDATE\""
  fi
  if [ "$NOFALLBACK" = "1" ]; then
    exit 1
  fi
  ak_log "launching unfiltered via rpgmaker-linux..."
  if [ "$DRYRUN" = "1" ]; then
    echo "$RPG_BIN --gamepath '$GAMEPATH'"
    exit 0
  fi
  [ "${MIGAKI_DEBUG:-0}" = "1" ] && set -x
  # NOTE: no exec so future traps survive; nothing shared is modified on this path.
  "$RPG_BIN" --gamepath "$GAMEPATH"
  exit $?
fi

# --- Chromium (MV/MZ) path: temporary Vulkan-flag patch, restored on exit ---
cleanup() { ak_template_restore; rpg_translate_cleanup; }
trap cleanup EXIT INT TERM
ak_template_patch
if [ "$DRYRUN" != "1" ]; then
  rpg_install_gs_fullscreen
fi
if [ "$TRANSLATE" = "1" ] && [ "$DRYRUN" != "1" ]; then
  rpg_translate_start
fi

# Stale Chromium singleton locks (from killed runs) break startup; clear them.
rm -f "$HOME/.config/RPG Maker MV/MZ (cicpoffs mount)/Singleton"* 2>/dev/null || true

# X11 ozone + Vulkan device for game+filter. ICD file names vary by distro.
export XDG_SESSION_TYPE=x11
case "${GPU:-auto}" in
  nvidia|amd|intel)
    # Honor the pick: on a hybrid laptop the active output may hang off a GPU
    # other than the one X11/XWayland renders with (here HDMI is on the dGPU
    # while the compositor is on the iGPU), and both can present. Only a manual
    # MIGAKI_FORCE_GPU forces the GLX/display vendor instead.
    _glx="$(ak_display_gpu_vendor || true)"
    if [ -n "${MIGAKI_FORCE_GPU:-}" ] && [ -n "$_glx" ] && [ "$_glx" != "$GPU" ]; then
      ak_log "MIGAKI_FORCE_GPU: using the display GPU ($_glx) instead of $GPU."
      GPU="$_glx"
    elif ! ak_present_gpu_vendors | grep -qx "$GPU"; then
      ak_log "note: '$GPU' drives no active output and is not the X11 renderer (${_glx:-unknown})."
      ak_log "      launching on '$GPU' as requested; if the window can't present, switch"
      ak_log "      the pick, or set MIGAKI_FORCE_GPU=1 to force ${_glx:-the display GPU}."
    fi
    if _icd="$(ak_icd_file "$GPU")"; then
      export VK_ICD_FILENAMES="$_icd"
    else
      ak_log "warning: no $GPU Vulkan ICD found; using the loader default"
      unset VK_ICD_FILENAMES
    fi
    unset _icd _glx
    ;;
  auto)
    # Prefer the GPU that owns the active output, not the boot/loader default.
    if _agpu="$(ak_output_gpu_vendor)" && _icd="$(ak_icd_file "$_agpu")"; then
      ak_log "auto GPU: $_agpu (owns the active output)"
      export VK_ICD_FILENAMES="$_icd"
    else
      unset VK_ICD_FILENAMES
    fi
    unset _agpu _icd
    ;;
  *) ak_die "--gpu needs nvidia, amd, intel or auto" ;;
esac
ak_vkbasalt_env "$VARIANT"

CMD=("$RPG_BIN")
[ -n "$NWJSVER" ] && CMD+=(--nwjsversion "$NWJSVER")
CMD+=(--gamepath "$GAMEPATH")

if [ "$DRYRUN" = "1" ]; then
  echo "filter=$VARIANT engine=mv-mz gpu=$GPU fps=$FPS hud=$HUD translate=$TRANSLATE (template patched temporarily)"
  if [ "$TRANSLATE" = "1" ]; then
    echo "inject: $(rpg_autoload_dir)/migaki_hook.js"
    echo "relay:  rpgmaker_bridge.py --port 6677 --gameid ${GAMEID:-<id>}"
  fi
  printf '%q ' "${CMD[@]}"
  echo
  cleanup
  trap - EXIT INT TERM
  exit 0
fi

[ "${MIGAKI_DEBUG:-0}" = "1" ] && set -x
# rpgmaker-linux sniffs $PWD for a game *before* it parses --gamepath. When
# $PWD isn't a game it latches `notfound`, then prints "Can't find any game in
# <gamepath>" and exits 1 once the game quits — the launch itself already
# worked. Start it inside the game dir (its own default when no --gamepath is
# given) so the probe finds the same game and the exit status stays truthful.
cd "$GAMEPATH"
# No exec (EXIT trap restores the template); clear stale NW.js runtimes first
# or a single-instance stale process would hijack this launch.
ak_kill_strays "$GAMEPATH"
"${CMD[@]}"
status=$?
cleanup
trap - EXIT INT TERM
exit $status
