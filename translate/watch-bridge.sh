#!/bin/bash
# watch-bridge.sh — session watchdog (NOTIFIER, not auto-healer).
# Why not auto-heal: Textractor can only join the game's Wine session at
# launch time (dual umu-run serializes); restarting the hooker means restarting
# the game, which would lose unsaved progress. So this script watches and
# notifies; the human decides.
# Usage: watch-bridge.sh [--once]
#   --once  single check, prints status, exits 0 (up) / 1 (bridge down, game up) / 2 (all down)
set -e
PORT=6677
DOWN_SINCE=0
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(dirname "$HERE")"

bridge_ok() {
  PYTHONPATH="$REPO" python3 - <<'PY' >/dev/null 2>&1
import sys
from core import process
raise SystemExit(0 if process.translate_bridge_ok() else 1)
PY
}
game_alive() {
  # Any translation host process for the current session: Textractor (Wine
  # hooker), wscript running a hook .vbs, or the Tyrano CDP hook.
  pgrep -f "[T]extractor.exe|[w]script.exe .*hook|[t]yrano_hook.py" >/dev/null 2>&1
}

status() {
  if bridge_ok; then
    echo up
  elif game_alive; then
    echo hooker-down
  else
    echo session-over
  fi
}

if [ "${1:-}" = "--once" ]; then
  case "$(status)" in
    up) echo "session healthy (game + authenticated bridge)"; exit 0 ;;
    hooker-down) echo "BRIDGE DOWN, game alive"; exit 1 ;;
    *) echo "session over"; exit 2 ;;
  esac
fi

if pgrep -f "[w]atch-bridge.sh" | grep -qv "^$$"; then
  echo "watcher already running"
  exit 0
fi

notify() { notify-send "vn-translate" "$1" 2>/dev/null || echo "WATCH: $1" >&2; }
notify "watching session (game + :$PORT bridge)"
while true; do
  case "$(status)" in
    up) DOWN_SINCE=0 ;;
    hooker-down)
      if [ "$DOWN_SINCE" = "0" ]; then DOWN_SINCE="$(date +%s)"; fi
      if [ "$(( $(date +%s) - DOWN_SINCE ))" -ge 60 ]; then
        notify "Textractor bridge down >60s, game still running. Close game, then: vn-launch.sh --game <id>"
        DOWN_SINCE="$(date +%s)"; sleep 300; continue
      fi
      ;;
    session-over) notify "session over, watcher exiting"; exit 0 ;;
  esac
  sleep 10
done
