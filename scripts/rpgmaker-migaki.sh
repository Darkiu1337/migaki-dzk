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
#                                  Clear 3D preset (Clear_Restore|Clear_Restore_AA|Clear_Restore_Vivid)
#   --gpu nvidia|amd|intel|auto  Vulkan device for game+filter (default: auto)
#   --fps N|vsync|off    MangoHud frame cap or VSync (default: off)
#   --fps-method M       auto|late|early (MangoHud fps_limit_method)
#   --present-mode M     auto|fifo|mailbox|fifo_relaxed|immediate (via MangoHud)
#   --hud                show MangoHud overlay (fps readout)
#   --hud-config OPTS    extra MangoHud options (comma separated, e.g. position=top-right)
#   --nwjsversion VER    pass through to rpgmaker-linux (e.g. 0.115.0)
#   --stop               end this game's session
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
FPS_METHOD="auto"
PRESENT_MODE="auto"
HUD=0
HUD_CONFIG=""
DRYRUN=0
GAMEID=""
CMD_MODE="run"

while [ $# -gt 0 ]; do
  case "$1" in
    --gamepath) GAMEPATH="$2"; shift 2 ;;
    --variant) VARIANT="$(ak_variant "${2:?--variant needs a variant name}")"; shift 2 ;;
    --gpu) GPU="$2"; shift 2 ;;
    --nwjsversion) NWJSVER="$2"; shift 2 ;;
    --fps) FPS="$2"; shift 2 ;;
    --fps-method) FPS_METHOD="${2:?--fps-method needs auto, late, or early}"; shift 2 ;;
    --present-mode) PRESENT_MODE="${2:?--present-mode needs auto, fifo, mailbox, fifo_relaxed, or immediate}"; shift 2 ;;
    --hud) HUD=1; shift ;;
    --hud-config) HUD_CONFIG="$2"; shift 2 ;;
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

rpg_autoload_dir() {
  local tpl
  tpl="$(ak_rpgmaker_template)" || return 1
  printf '%s/jspatches/plugins_autoload' "$(dirname "$tpl")"
}
rpg_clean_autoload() {
  local d
  d="$(rpg_autoload_dir 2>/dev/null || true)"
  if [ -n "$d" ]; then
    rm -f "$d/migaki_gs_fullscreen.js" "$d/migaki_hook.js"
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

if [ "$CMD_MODE" = "stop" ]; then
  ak_kill_strays "$GAMEPATH"
  rpg_clean_autoload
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

ak_mangohud_env "$FPS" "$HUD" "$HUD_CONFIG" "$FPS_METHOD" "$PRESENT_MODE"

# Engine sniff via the shared detector (MV/MZ incl. www/ & nested/WebView2 normalization).
_DETECT="$(ak_detect_engine "$GAMEPATH")"
ENGINE="${_DETECT%%|*}"; _rest="${_DETECT#*|}"
_RUNNER="${_rest%%|*}"; _rest="${_rest#*|}"
_CONF="${_rest%%|*}"; _rest="${_rest#*|}"
GAMEPATH="${_rest%%|*}"; DETAIL="${_rest#*|}"
unset _DETECT _rest _RUNNER _CONF
ak_log "engine: $ENGINE — $DETAIL"

# Resolve layout metadata for MV/MZ so nested/WebView2 portable builds launch
# through Migaki's isolated NW.js staging path without modifying the game folder.
LAYOUT=""
WEB_ROOT=""
IS_WEBVIEW2="0"
SAVE_DIR=""
GAME_TITLE=""
WIN_W="1280"
WIN_H="720"
WIN_ICON=""
if [ "$ENGINE" = "rpgmaker-mv" ]; then
  _LAYOUT_META="$(env PYTHONPATH="$MIGAKI_ROOT" python3 - "$GAMEPATH" <<'PY' 2>/dev/null || true
import sys
from core import detect
info = detect.rpgmaker_layout(sys.argv[1])
def clean(v):
    return str(v if v is not None else "").replace("\x1f", " ").replace("\n", " ").replace("\r", " ")
print("\x1f".join([
    clean(info.get("layout")),
    clean(info.get("web_root")),
    "1" if info.get("is_webview2") else "0",
    clean(info.get("save_dir")),
    clean(info.get("title")),
    clean(info.get("width") or 1280),
    clean(info.get("height") or 720),
    clean(info.get("icon")),
]))
PY
)"
  if [ -n "$_LAYOUT_META" ]; then
    IFS=$'\x1f' read -r LAYOUT WEB_ROOT IS_WEBVIEW2 SAVE_DIR GAME_TITLE WIN_W WIN_H WIN_ICON <<< "$_LAYOUT_META"
  fi
  unset _LAYOUT_META
fi

if [ "$ENGINE" = "rpgmaker-mv" ] && { [ "$LAYOUT" = "nested" ] || [ "$IS_WEBVIEW2" = "1" ]; }; then
  [ -n "$WEB_ROOT" ] && [ -d "$WEB_ROOT" ] || ak_die "RPG Maker web root not found for: $GAMEPATH"
  NW_BIN="$(ak_nwjs_clean_bin)" || ak_die "NW.js runtime not found (run ./install.sh to install rpgmaker-linux/NW.js)"
  export XDG_SESSION_TYPE=x11
  ak_gpu_icd_env "${GPU:-auto}"
  ak_vkbasalt_env "$VARIANT"

  STAGE_BASE="$HOME/.cache/migaki/nw-stage"
  mkdir -p "$STAGE_BASE"
  STAGE_DIR="$(mktemp -d "$STAGE_BASE/migaki-nw-XXXXXX")"
  cleanup_direct() { rm -rf "$STAGE_DIR"; }
  trap cleanup_direct EXIT INT TERM

  for _entry in "$WEB_ROOT"/* "$WEB_ROOT"/.[!.]* "$WEB_ROOT"/..?*; do
    [ -e "$_entry" ] || [ -L "$_entry" ] || continue
    _name="$(basename "$_entry")"
    case "$_name" in
      package.json|linux-webview-shim.js|_migaki_webview_shim.js|_migaki_gs_fullscreen.js) continue ;;
    esac
    ln -s "$_entry" "$STAGE_DIR/$_name"
  done
  unset _entry _name
  ln -s "$MIGAKI_ROOT/scripts/migaki-webview-shim.js" "$STAGE_DIR/_migaki_webview_shim.js"

  INJECT_END=""
  if [ -n "${MIGAKI_GAMESCOPE_RENDER:-}" ]; then
    INJECT_END="_migaki_gs_fullscreen.js"
    cat > "$STAGE_DIR/$INJECT_END" <<'JS'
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
  fi

  env PYTHONPATH="$MIGAKI_ROOT" python3 - "$STAGE_DIR/package.json" "$GAME_TITLE" "$WIN_W" "$WIN_H" "$WIN_ICON" "$INJECT_END" <<'PY'
import json, os, sys
out_path, title, w_raw, h_raw, icon, inject_end = sys.argv[1:7]
try:
    w = max(1, int(w_raw))
except ValueError:
    w = 1280
try:
    h = max(1, int(h_raw))
except ValueError:
    h = 720
args = (
    "--enable-webgl --ignore-gpu-blacklist --ignore-gpu-blocklist "
    "--force-gpu-rasterization --enable-gpu-rasterization --enable-zero-copy "
    "--enable-gpu-async-worker-context --autoplay-policy=no-user-gesture-required "
    "--enable-logging=stderr --use-gl=angle --use-angle=gl"
)
if not os.environ.get("DISABLE_VKBASALT"):
    args += " --disable-gpu-sandbox --enable-features=Vulkan"
win = {
    "title": title or "Migaki RPG Maker",
    "toolbar": False,
    "width": w,
    "height": h,
}
if icon:
    win["icon"] = icon
gs_res = os.environ.get("MIGAKI_GAMESCOPE_RENDER", "").strip().lower()
if "x" in gs_res:
    try:
        gw, gh = (int(x) for x in gs_res.split("x", 1))
        if gw > 0 and gh > 0:
            win["width"] = gw
            win["height"] = gh
            win["frame"] = False
            win["resizable"] = False
    except ValueError:
        pass
manifest = {
    "name": title or "migaki-rpgmaker",
    "main": "index.html",
    "inject_js_start": "_migaki_webview_shim.js",
    "chromium-args": args,
    "window": win,
}
if inject_end:
    manifest["inject_js_end"] = inject_end
with open(out_path, "w", encoding="utf-8") as f:
    json.dump(manifest, f, indent=2, ensure_ascii=False)
PY

  [ -n "$SAVE_DIR" ] || SAVE_DIR="$GAMEPATH/Save"
  export MIGAKI_SAVE_DIR="$SAVE_DIR"
  export FUTAGENIC_SAVE_DIR="$SAVE_DIR"

  PROFILE_SLUG="$(env PYTHONPATH="$MIGAKI_ROOT" python3 - "$GAMEPATH" <<'PY'
import os, sys
from core.library import slugify
print(slugify(os.path.basename(sys.argv[1].rstrip(os.sep))))
PY
)"
  PROFILE_DIR="$HOME/.cache/migaki/nw-profiles/${PROFILE_SLUG:-game}"
  CMD=("$NW_BIN" "--ozone-platform=x11" "--user-data-dir=$PROFILE_DIR" "$STAGE_DIR")

  if [ "$DRYRUN" = "1" ]; then
    echo "filter=$VARIANT engine=mv-mz-direct gpu=$GPU fps=$FPS hud=$HUD web_root=$WEB_ROOT"
    printf '%q ' "${CMD[@]}"
    echo
    cleanup_direct
    trap - EXIT INT TERM
    exit 0
  fi

  mkdir -p "$SAVE_DIR" "$PROFILE_DIR"
  rm -f "$PROFILE_DIR/Singleton"* 2>/dev/null || true
  [ "${MIGAKI_DEBUG:-0}" = "1" ] && set -x
  cd "$GAMEPATH"
  ak_kill_strays "$GAMEPATH"
  status=0
  "${CMD[@]}" || status=$?
  cleanup_direct
  trap - EXIT INT TERM
  exit $status
fi

# rpgmaker-linux launches every game from its shared NW.js manifest
# (packagefiles/package.json), so only the presence of a root package.json
# matters for MV/MZ sniffing. Create a minimal one when a repack lacks it;
# existing manifests are never rewritten.
if [ "$ENGINE" = "rpgmaker-mv" ] && [ ! -f "$GAMEPATH/package.json" ]; then
  env PYTHONPATH="$MIGAKI_ROOT" python3 -m core rpgmaker-ensure-package \
    --path "$GAMEPATH" >/dev/null 2>&1 || true
fi
RPG_BIN="$(ak_rpgmaker_bin)" || ak_die "rpgmaker-linux not found (run ./install.sh)"

# Clear any stale gamescope helper left behind by a crashed run.
rpg_clean_autoload
if [ "$ENGINE" != "rpgmaker-mv" ]; then
  ak_template_restore
  EXE_CANDIDATE="$(find "$GAMEPATH" -maxdepth 1 -iname 'Game.exe' | head -n 1)"
  ak_log "not an MV/MZ (Chromium) game: vkBasalt filtering is not possible here."
  ak_log "(if you picked a www/ subfolder, try its parent folder instead.)"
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
cleanup() { ak_template_restore; rpg_clean_autoload; }
trap cleanup EXIT INT TERM
ak_template_patch
if [ "$DRYRUN" != "1" ]; then
  rpg_install_gs_fullscreen
fi

# Stale Chromium singleton locks (from killed runs) break startup; clear them.
rm -f "$HOME/.config/RPG Maker MV/MZ (cicpoffs mount)/Singleton"* 2>/dev/null || true

# X11 ozone + Vulkan device for game+filter. ICD file names vary by distro.
export XDG_SESSION_TYPE=x11
ak_gpu_icd_env "${GPU:-auto}"
ak_vkbasalt_env "$VARIANT"

CMD=("$RPG_BIN")
[ -n "$NWJSVER" ] && CMD+=(--nwjsversion "$NWJSVER")
CMD+=(--gamepath "$GAMEPATH")

if [ "$DRYRUN" = "1" ]; then
  echo "filter=$VARIANT engine=mv-mz gpu=$GPU fps=$FPS hud=$HUD (template patched temporarily)"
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
