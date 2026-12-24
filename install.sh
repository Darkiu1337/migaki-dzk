#!/usr/bin/env bash
# install.sh — unified installer for migaki-linux.
#
# Idempotent setup: distro packages, native Qt Quick GUI, vkBasalt, gamescope
# (CuNNy 2x upscaler), verified Proton, RPGMaker support, shaders, VN
# translation (Textractor + DeepL), textbox Top, symlinks, and desktop entry.
# Never overwrites your library (~/.config/migaki/games.json) or config.json.
#
# Usage: ./install.sh [--check-only] [--dry-run] [--ask] [--no-desktop] [--no-symlink]
#   --check-only   audit only; exit 1 if a required tool is missing
#   --dry-run      print what would be installed, change nothing
#   --ask          confirm each optional component (default: install all)
#   --no-desktop   skip the .desktop entry and icons
#   --no-symlink   do not create ~/.local/bin symlinks/wrappers
#
# Internal (used by runtime self-heal):
#   --fetch-vendor [--bridge fixed|stock] [--all] [--dir DIR]
#   --provision-textractor [--prefix DIR] [--bridge fixed|stock]
#                          [--vendor-dir DIR] [--no-link]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SAFE_EXTRACT="$ROOT/scripts/safe_extract.py"
RUNTIME_DIR="$ROOT/runtime"
VENDOR_DIR_DEFAULT="$ROOT/translate/vendor"
LOG_FILE="${MIGAKI_INSTALL_LOG:-$HOME/.cache/migaki/install.log}"

# ===========================================================================
# Terminal UI kit (Omarchy aesthetic: crisp, quiet, ANSI-clean)
# ===========================================================================
IS_TTY=0
if [ -t 1 ] && [ -z "${NO_COLOR:-}" ] && [ "${TERM:-dumb}" != "dumb" ]; then
  IS_TTY=1
  C_RESET=$'\033[0m';  C_BOLD=$'\033[1m';   C_DIM=$'\033[2m'
  C_ACCENT=$'\033[36m'; C_BLUE=$'\033[34m'; C_GREEN=$'\033[32m'
  C_YELLOW=$'\033[33m'; C_RED=$'\033[31m'
else
  C_RESET=""; C_BOLD=""; C_DIM=""; C_ACCENT=""
  C_BLUE=""; C_GREEN=""; C_YELLOW=""; C_RED=""
fi

STEP_CUR=0
STEP_TOTAL=13

banner() {
  local mode_label="$1"
  local pad=$(( 54 - ${#mode_label} ))
  [ "$pad" -lt 0 ] && pad=0
  local spaces=""
  [ "$pad" -gt 0 ] && printf -v spaces '%*s' "$pad" ""
  printf '\n'
  printf '%s┌──────────────────────────────────────────────────────────┐%s\n' "$C_DIM" "$C_RESET"
  printf '%s│%s  %s%sMigaki%s  %sAnime4K Restore · CuNNy 2x · Runner Tools%s       %s│%s\n' \
    "$C_DIM" "$C_RESET" "$C_BOLD" "$C_ACCENT" "$C_RESET" "$C_DIM" "$C_RESET" "$C_DIM" "$C_RESET"
  printf '%s│%s  %s%s%s%s  %s│%s\n' "$C_DIM" "$C_RESET" "$C_DIM" "$mode_label" "$spaces" "$C_RESET" "$C_DIM" "$C_RESET"
  printf '%s└──────────────────────────────────────────────────────────┘%s\n' "$C_DIM" "$C_RESET"
}

step() {
  STEP_CUR=$((STEP_CUR + 1))
  printf '\n%s[%2d/%d]%s %s%s%s\n' "$C_ACCENT" "$STEP_CUR" "$STEP_TOTAL" "$C_RESET" "$C_BOLD" "$*" "$C_RESET"
}
ok()   { printf '  %s✓%s %s\n' "$C_GREEN" "$C_RESET" "$*"; }
miss() { printf '  %s✗%s %s\n' "$C_RED" "$C_RESET" "$*"; }
note() { printf '  %s·%s %s%s%s\n' "$C_DIM" "$C_RESET" "$C_DIM" "$*" "$C_RESET"; }
warn() { printf '  %s!%s %s\n' "$C_YELLOW" "$C_RESET" "$*"; }
err()  { printf '  %s✗%s %s\n' "$C_RED" "$C_RESET" "$*" >&2; }

box_start() {
  printf '\n%s┌─ %s%s%s%s%s\n' "$C_DIM" "$C_RESET" "$C_BOLD" "$1" "$C_RESET" "$C_DIM"
}
box_line() {
  printf '%s│%s  %s\n' "$C_DIM" "$C_RESET" "$*"
}
box_end() {
  printf '%s└──────────────────────────────────────────────────────────%s\n' "$C_DIM" "$C_RESET"
}

# Run a long command cleanly with a braille spinner on TTYs and full output
# logged to $LOG_FILE; prints the last lines automatically on failure.
run_logged() { # <label> <cmd...>
  local label="$1"; shift
  mkdir -p "$(dirname "$LOG_FILE")"
  local t0; t0="$(date +%s)"
  printf '\n=== %s (%s) ===\n' "$label" "$(date -Is)" >> "$LOG_FILE"

  if [ "$IS_TTY" = "0" ]; then
    note "$label..."
    if "$@" >> "$LOG_FILE" 2>&1; then
      local dt=$(( $(date +%s) - t0 ))
      ok "$label (${dt}s)"
      return 0
    fi
    err "$label failed (see $LOG_FILE)"
    tail -n 20 "$LOG_FILE" | sed 's/^/    /' >&2 || true
    return 1
  fi

  local frames=('⠋' '⠙' '⠹' '⠸' '⠼' '⠴' '⠦' '⠧' '⠇' '⠏')
  local i=0 pid rc=0
  "$@" >> "$LOG_FILE" 2>&1 &
  pid=$!
  while kill -0 "$pid" 2>/dev/null; do
    printf '\r  %s%s%s %s' "$C_ACCENT" "${frames[$i]}" "$C_RESET" "$label"
    i=$(( (i + 1) % 10 ))
    sleep 0.08
  done
  wait "$pid" || rc=$?
  local dt=$(( $(date +%s) - t0 ))
  if [ "$rc" -eq 0 ]; then
    printf '\r\033[2K  %s✓%s %s %s(%ds)%s\n' "$C_GREEN" "$C_RESET" "$label" "$C_DIM" "$dt" "$C_RESET"
    return 0
  fi
  printf '\r\033[2K  %s✗%s %s %s(exit %d — %s)%s\n' "$C_RED" "$C_RESET" "$label" "$C_DIM" "$rc" "$LOG_FILE" "$C_RESET" >&2
  tail -n 15 "$LOG_FILE" | sed 's/^/    /' >&2 || true
  return "$rc"
}

# ===========================================================================
# CLI flags
# ===========================================================================
CHECK_ONLY=0; DRY_RUN=0; DESKTOP=1; SYMLINK=1; ASSUME_YES=1
MODE="install"
FETCH_DIR="$VENDOR_DIR_DEFAULT"; FETCH_ALL=0
PROV_PREFIX=""; PROV_VDIR="$VENDOR_DIR_DEFAULT"; PROV_LINK=1
HIDDEN_BRIDGE="stock"

usage() {
  cat <<'EOF'
install.sh — unified installer for migaki-linux.

Usage: ./install.sh [--check-only] [--dry-run] [--ask] [--no-desktop] [--no-symlink] [--gui-only] [--uninstall]
  --check-only   audit only; exit 1 if a required tool is missing
  --dry-run      show planned actions without changing anything
  --ask          ask before each optional component (default: install all)
  --no-desktop   skip .desktop entry and app icons
  --no-symlink   skip ~/.local/bin wrapper and symlinks
  --gui-only     rebuild and refresh only the Qt Quick GUI, wrapper, and desktop entry
  --uninstall    delegate to uninstall.sh
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --check-only) CHECK_ONLY=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --desktop) DESKTOP=1; shift ;;
    --no-desktop) DESKTOP=0; shift ;;
    --no-symlink) SYMLINK=0; shift ;;
    --gui-only) MODE="gui-only"; shift ;;
    --uninstall) shift; exec "$ROOT/uninstall.sh" "$@" ;;
    --ask) ASSUME_YES=0; shift ;;
    -y|--yes) ASSUME_YES=1; shift ;;
    --help|-h) usage; exit 0 ;;
    --fetch-vendor) MODE="fetch"; shift ;;
    --provision-textractor) MODE="provision"; shift ;;
    --dir) FETCH_DIR="${2:?--dir needs a path}"; shift 2 ;;
    --all) FETCH_ALL=1; shift ;;
    --prefix) PROV_PREFIX="${2:?--prefix needs a path}"; shift 2 ;;
    --bridge) HIDDEN_BRIDGE="${2:?--bridge needs stock|fixed}"; shift 2 ;;
    --vendor-dir) PROV_VDIR="${2:?--vendor-dir needs a path}"; shift 2 ;;
    --no-link) PROV_LINK=0; shift ;;
    *) err "unknown option $1 (see --help)"; exit 1 ;;
  esac
done

OS_RELEASE="${MIGAKI_OS_RELEASE:-/etc/os-release}"

# ===========================================================================
# Prompts & unified JSON config helpers
# ===========================================================================
tty_readable() { [ -c /dev/tty ] && { true </dev/tty; } 2>/dev/null; }
_prompt_read() {
  if tty_readable; then read -r "$1" </dev/tty || eval "$1=''"
  else read -r "$1" || eval "$1=''"; fi
}
confirm() {
  [ "$ASSUME_YES" = "1" ] && return 0
  local ans
  while true; do
    printf '  %s?%s %s %s[Y/n]%s ' "$C_ACCENT" "$C_RESET" "$1" "$C_DIM" "$C_RESET"
    _prompt_read ans
    case "$ans" in ""|[Yy]|[Yy][Ee][Ss]) return 0 ;; [Nn]|[Nn][Oo]) return 1 ;; *) note "please answer y or n." ;; esac
  done
}

json_get_key() { # <file> <key> [default]
  python3 - "$1" "$2" "${3:-}" <<'PY' 2>/dev/null || printf '%s' "${3:-}"
import json, sys
p, k, default = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    d = json.load(open(p, encoding="utf-8"))
    v = d.get(k, default) if isinstance(d, dict) else default
    print(default if v is None else v)
except (OSError, ValueError):
    print(default)
PY
}

json_set_key() { # <file> <key> <value> [only-if-empty=0]
  python3 - "$1" "$2" "$3" "${4:-0}" <<'PY'
import fcntl, json, os, sys, tempfile
p, k, v, only_empty = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] == "1"
parent = os.path.dirname(os.path.abspath(p)) or "."
os.makedirs(parent, exist_ok=True)
lock_fd = os.open(p + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
try:
    fcntl.flock(lock_fd, fcntl.LOCK_EX)
    raw = None
    try:
        with open(p, "rb") as f:
            raw = f.read()
        d = json.loads(raw.decode("utf-8"))
        if not isinstance(d, dict):
            raise ValueError("top-level JSON value must be an object")
    except FileNotFoundError:
        d = {}
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        print(f"error: refusing to overwrite invalid JSON in {p}: {exc}", file=sys.stderr)
        raise SystemExit(1)
    if only_empty and d.get(k):
        raise SystemExit(0)
    d[k] = v
    if raw:
        bak = p + ".bak"
        for i in range(4, 0, -1):
            src = f"{bak}.{i-1}" if i > 1 else bak
            dst = f"{bak}.{i}"
            if os.path.isfile(src):
                os.replace(src, dst)
            elif os.path.isfile(dst):
                os.remove(dst)
        with open(bak, "wb") as bf:
            bf.write(raw)
            bf.flush()
            os.fsync(bf.fileno())
    fd, tmp = tempfile.mkstemp(prefix="." + os.path.basename(p) + ".", suffix=".tmp", dir=parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(d, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
finally:
    fcntl.flock(lock_fd, fcntl.LOCK_UN)
    os.close(lock_fd)
PY
}

config_set_key()    { json_set_key "$HOME/.config/migaki/config.json" "$1" "$2" 0; }
translate_set_key() { json_set_key "$ROOT/translate/config.json" "$1" "$2" 0; }

vkbasalt_layer_present() {
  local d
  for d in "$HOME/.config/vulkan/implicit_layer.d" "$HOME/.local/share/vulkan/implicit_layer.d" \
           /usr/local/share/vulkan/implicit_layer.d /usr/share/vulkan/implicit_layer.d; do
    [ -d "$d" ] || continue
    find "$d" -maxdepth 1 -iname '*vkbasalt*.json' -print -quit 2>/dev/null | grep -q . && return 0
  done
  return 1
}

detect_gpu_vendor() {
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then echo nvidia; return 0; fi
  ls /usr/share/vulkan/icd.d/nvidia_icd*.json >/dev/null 2>&1 && { echo nvidia; return 0; }
  if command -v lspci >/dev/null 2>&1; then
    lspci -nnk 2>/dev/null | grep -qi 'nvidia' && { echo nvidia; return 0; }
    lspci -nnk 2>/dev/null | grep -qi 'amd\|radeon' && { echo amd; return 0; }
    lspci -nnk 2>/dev/null | grep -qi 'intel.*vga\|intel.*graphics\|intel.*display' && { echo intel; return 0; }
  fi
  ls /usr/share/vulkan/icd.d/radeon_icd*.json /usr/share/vulkan/icd.d/amd_icd*.json >/dev/null 2>&1 && { echo amd; return 0; }
  ls /usr/share/vulkan/icd.d/intel_icd*.json /usr/share/vulkan/icd.d/intel_hasvk*.json >/dev/null 2>&1 && { echo intel; return 0; }
  echo unknown
}

lib32_provider_pkg() {
  case "$(detect_gpu_vendor)" in
    nvidia) echo lib32-nvidia-utils ;;
    amd) echo lib32-vulkan-radeon ;;
    intel) echo lib32-vulkan-intel ;;
    *) echo "" ;;
  esac
}

# ===========================================================================
# Package manager abstraction (Arch / Debian / Fedora)
# ===========================================================================
detect_pm() {
  local id="" like=""
  if [ -r "$OS_RELEASE" ]; then
    id="$(sed -n 's/^ID=//p' "$OS_RELEASE" | head -n1 | tr -d '"')"
    like="$(sed -n 's/^ID_LIKE=//p' "$OS_RELEASE" | head -n1 | tr -d '"')"
  fi
  case " $id $like " in
    *" arch "*|*" manjaro "*|*" endeavouros "*|*" cachyos "*|*" omarchy "*|*" artix "*) echo arch ;;
    *" debian "*|*" ubuntu "*|*" linuxmint "*|*" pop "*|*" kali "*|*" parrot "*|*" neon "*|*" zorin "*|*" elementary "*) echo deb ;;
    *" fedora "*|*" rhel "*|*" centos "*|*" nobara "*|*" bazzite "*) echo fed ;;
    *) echo "" ;;
  esac
}
PM="$(detect_pm)"
case "$PM" in arch) PM_NAME=pacman ;; deb) PM_NAME=apt ;; fed) PM_NAME=dnf ;; *) PM_NAME="" ;; esac

pkg_available() {
  case "$PM" in
    arch) pacman -Si "$1" >/dev/null 2>&1 ;;
    deb)  apt-cache show "$1" >/dev/null 2>&1 ;;
    fed)  dnf -q list --available "$1" >/dev/null 2>&1 ;;
    *)    return 1 ;;
  esac
}
pm_update() {
  case "$PM" in
    deb)  sudo apt-get update -qq || true ;;
    arch) sudo pacman -Sy >/dev/null 2>&1 || true ;;
    fed)  sudo dnf -q makecache 2>/dev/null || true ;;
  esac
}
pm_install_batch() {
  [ "$#" -gt 0 ] || return 0
  case "$PM" in
    arch) sudo pacman -S --needed --noconfirm "$@" ;;
    deb)  sudo apt-get install -y "$@" ;;
    fed)  sudo dnf install -y "$@" ;;
    *)    warn "no package manager detected — install manually: $*"; return 1 ;;
  esac
}
pm_col() { case "$PM" in arch) echo "$1" ;; deb) echo "$2" ;; fed) echo "$3" ;; *) echo "" ;; esac; }

PKGS=(); PKG_FILES=(); PIP_PKGS=(); NOTES=()
declare -A _seen_pkg=()
add_pkg() { local p; for p in "$@"; do [ -n "$p" ] || continue; [ -n "${_seen_pkg[$p]:-}" ] && continue; _seen_pkg[$p]=1; PKGS+=("$p"); done; }
add_pip() { PIP_PKGS+=("$1"); }
add_note() { NOTES+=("$1"); }

DEPS="python3:python|python3|python3
jq:jq|jq|jq
git:git|git|git
curl:curl|curl|curl
tar:tar|tar|tar
zenity:zenity|zenity|zenity
gum:gum|@gum|gum
mangohud:mangohud|mangohud|mangohud
vkcube:vulkan-tools|vulkan-tools|vulkan-tools
glxinfo:@glxinfo|@glxinfo|@glxinfo
pgrep:procps-ng|procps|procps-ng
icoextract:icoextract|python3-icoextract|@pip:icoextract"

# ===========================================================================
# GitHub release & GUI path helpers
# ===========================================================================
gh_latest_tag() {
  curl -sL -o /dev/null -w '%{url_effective}' --max-time 30 \
    "https://github.com/$1/releases/latest" | sed 's|.*/tag/||'
}
fetch_latest_asset() {
  local repo="$1" re="$2" tag
  tag="$(gh_latest_tag "$repo")"
  [ -n "$tag" ] || return 1
  curl -sL --max-time 30 "https://github.com/$repo/releases/expanded_assets/$tag" \
    | grep -oE "$re" | sort -u | tail -n1
}
download_asset() {
  local repo="$1" asset="$2" dest="$3" sha="${4:-}" tag
  if [ -z "$sha" ]; then
    err "refusing unverified download of $asset (no pin; install manually or set its *_SHA256 variable)"
    return 1
  fi
  tag="$(gh_latest_tag "$repo")"
  [ -n "$tag" ] || return 1
  curl -fL --retry 3 --retry-all-errors --max-time 300 \
    -o "$dest/$asset" "https://github.com/$repo/releases/download/$tag/$asset" || return 1
  if [ "$(sha256sum "$dest/$asset" 2>/dev/null | cut -d' ' -f1)" != "$sha" ]; then
    err "checksum mismatch for $asset"
    rm -f "$dest/$asset"
    return 1
  fi
}

GUI_BIN=""
gui_binary_path() {
  local cand="$ROOT/gui/build/migaki-gui"
  [ -x "$cand" ] && { printf '%s\n' "$cand"; return 0; }
  return 1
}

umu_deb_suffix() {
  local id="" codename="" vid=""
  if [ -r "$OS_RELEASE" ]; then
    id="$(sed -n 's/^ID=//p' "$OS_RELEASE" | head -n1 | tr -d '"')"
    codename="$(sed -n 's/^VERSION_CODENAME=//p' "$OS_RELEASE" | head -n1 | tr -d '"')"
    vid="$(sed -n 's/^VERSION_ID=//p' "$OS_RELEASE" | head -n1 | tr -d '"')"
  fi
  case "$id" in
    ubuntu) case "$codename" in resolute) echo ubuntu-resolute ;; *) echo ubuntu-noble ;; esac ;;
    debian) case "$vid" in 13|14) echo debian-13 ;; *) echo debian-12 ;; esac ;;
    *) echo ubuntu-noble ;;
  esac
}
fedora_major() { sed -n 's/^VERSION_ID=//p' "$OS_RELEASE" 2>/dev/null | head -n1 | tr -d '"' | cut -d. -f1; }

# ===========================================================================
# Chromium helpers (DeepL CDP automation)
# ===========================================================================
chromium_default_bin() {
  command -v xdg-settings >/dev/null 2>&1 || return 0
  local id desktop exe d
  id="$(xdg-settings get default-web-browser 2>/dev/null)" || return 0
  [ -n "$id" ] || return 0
  for d in "$HOME/.local/share/applications" /usr/local/share/applications /usr/share/applications; do
    [ -f "$d/$id" ] && { desktop="$d/$id"; break; }
  done
  [ -n "$desktop" ] || return 0
  exe="$(grep -m1 '^Exec=' "$desktop" | cut -d= -f2- | awk '{print $1}')"
  [ -n "$exe" ] || return 0
  case "$exe" in
    /*) [ -x "$exe" ] && printf '%s' "$exe" ;;
    *) command -v "$exe" 2>/dev/null ;;
  esac
}
chromium_is() {
  [ -n "$1" ] && [ -x "$1" ] || return 1
  "$1" --version 2>/dev/null | grep -qi "chromium\|chrome\|brave\|vivaldi\|opera\|edge"
}
chromium_any_present() {
  local c; c="$(chromium_default_bin)" || true
  chromium_is "$c" && return 0
  for c in brave brave-browser brave-origin chromium chromium-browser google-chrome google-chrome-stable chrome microsoft-edge microsoft-edge-stable vivaldi opera; do
    c="$(command -v "$c" 2>/dev/null)" || continue
    chromium_is "$c" && return 0
  done
  return 1
}
chromium_smoke() {
  local bin="$1" port tmpd pid i
  command -v curl >/dev/null 2>&1 || return 1
  port=$((20000 + RANDOM % 20000))
  tmpd="$(mktemp -d)" || return 1
  "$bin" --headless --no-first-run --remote-debugging-port="$port" \
    --remote-allow-origins="http://127.0.0.1:$port" --user-data-dir="$tmpd" about:blank >/dev/null 2>&1 &
  pid=$!
  for i in $(seq 1 20); do
    if curl -sf --max-time 2 "http://127.0.0.1:$port/json/version" >/dev/null 2>&1; then
      kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; rm -rf "$tmpd"; return 0
    fi
    sleep 0.3
  done
  kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; rm -rf "$tmpd"
  return 1
}
pick_chromium() {
  local c
  TRANSLATE_BROWSER_PICK=""
  c="$(chromium_default_bin)" || true
  if chromium_is "$c" && chromium_smoke "$c"; then TRANSLATE_BROWSER_PICK="$c"; return 0; fi
  for c in brave brave-browser brave-origin chromium chromium-browser google-chrome google-chrome-stable chrome microsoft-edge microsoft-edge-stable vivaldi opera; do
    c="$(command -v "$c" 2>/dev/null)" || continue
    if chromium_is "$c" && chromium_smoke "$c"; then TRANSLATE_BROWSER_PICK="$c"; return 0; fi
  done
  return 1
}

# ===========================================================================
# Textractor vendor fetch & provisioning (internal self-heal mode included)
# ===========================================================================
vendor_dl() {
  local url="$1" sha="$2" dest="$3" tmp="$3.dl-tmp.$$"
  if [ -z "$sha" ]; then
    err "refusing unverified vendor download: $(basename "$dest")"
    return 1
  fi
  if [ -f "$dest" ] && [ "$(sha256sum "$dest" | cut -d' ' -f1)" = "$sha" ]; then
    note "cached: $(basename "$dest")"; return 0
  fi
  note "fetching $(basename "$dest")..."
  curl -fL --retry 3 -o "$tmp" "$url" || { rm -f "$tmp"; return 1; }
  [ "$(sha256sum "$tmp" 2>/dev/null | cut -d' ' -f1)" = "$sha" ] \
    || { warn "checksum mismatch: $dest"; rm -f "$tmp"; return 1; }
  mv "$tmp" "$dest"
}

install__fetch_vendor() {
  local vdir="$VENDOR_DIR_DEFAULT" bridge="stock" all=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --dir) vdir="${2:?--dir needs a path}"; shift 2 ;;
      --bridge) bridge="${2:?--bridge needs stock|fixed}"; shift 2 ;;
      --all) all=1; shift ;;
      *) err "fetch-vendor: unknown option $1"; return 2 ;;
    esac
  done
  mkdir -p "$vdir"

  local TRX_TAG="${TRX_TAG:-dev}" TRX_ZIP="Textractor_260801.zip"
  local TRX_URL="https://github.com/Chenx221/Textractor/releases/download/${TRX_TAG}/${TRX_ZIP}"
  local TRX_SHA="86346c71ba961e993b8b40419d8720204ccaf8fe20606bbd267eb765ba2ff2ef"
  local WS_TAG="${WS_TAG:-0.2.0}"
  local WS86_URL="https://github.com/kuroahna/textractor_websocket/releases/download/${WS_TAG}/textractor_websocket_x86.zip"
  local WS86_SHA="4e28ae0661433caa5d31904430650be1a81c47c80d63f5ddb0ba93470c150875"
  local WS64_URL="https://github.com/kuroahna/textractor_websocket/releases/download/${WS_TAG}/textractor_websocket_x64.zip"
  local WS64_SHA="16bbad511d0a43fa0e686144c4a507ec307745dba51f166fa822a094a26c75bf"

  if ! vendor_dl "$TRX_URL" "$TRX_SHA" "$vdir/$TRX_ZIP"; then
    err "pinned Textractor asset unavailable or failed checksum ($TRX_ZIP @ $TRX_TAG); install it manually into $vdir"
    return 1
  fi
  vendor_dl "$WS86_URL" "$WS86_SHA" "$vdir/textractor_websocket_x86.zip" || return 1
  vendor_dl "$WS64_URL" "$WS64_SHA" "$vdir/textractor_websocket_x64.zip" || return 1

  if [ "$bridge" = "fixed" ]; then
    # NOTE (E5 partial/blocked): these prebuilt fixed DLLs add host-safety and
    # thread tagging only. They still bind 0.0.0.0:6677 without token
    # verification; translate/bridge-fork.patch does not add loopback/token
    # auth, so a rebuild would require extending the Rust patch first (see
    # docs/translate.md). Do not claim full :6677 hardening until then.
    local arch FIXED_SHA src dst
    for arch in x86 x64; do
      case "$arch" in
        x86) FIXED_SHA="acc84db3227dc833a4895b6242c1e3fb0353bd87a43a730a39a15d853006b114" ;;
        x64) FIXED_SHA="4e2f4e544b744ea8bb183f77074b876ce9f145ddeabf3d17ca305135f4b6727f" ;;
      esac
      src="$ROOT/translate/bridge-fixed/textractor_websocket_${arch}.dll"
      dst="$vdir/bridge-fixed/textractor_websocket_${arch}.dll"
      if [ ! -f "$src" ]; then
        warn "missing $src"
      elif [ "$(sha256sum "$src" | cut -d' ' -f1)" != "$FIXED_SHA" ]; then
        warn "checksum mismatch: $src"
      else
        mkdir -p "$vdir/bridge-fixed"
        cp -f "$src" "$dst"
      fi
    done
  fi

  local _zip _dest _done
  for _zip in "$vdir"/Textractor*.zip; do
    [ -f "$_zip" ] || continue
    _dest="$vdir/textractor-full"
    _done="$_dest.complete"
    if [ ! -f "$_done" ]; then
      if ! python3 "$SAFE_EXTRACT" zip "$_zip" "$_dest"; then
        rm -rf "$_dest" "$_done"
        err "unsafe or corrupt Textractor archive"
        return 1
      fi
      : > "$_done"
    fi
    break
  done
  for _zip in "$vdir/textractor_websocket_x86.zip" "$vdir/textractor_websocket_x64.zip"; do
    [ -f "$_zip" ] || continue
    _dest="$vdir/$(basename "${_zip%.zip}" | sed 's/^textractor_websocket_/ws-/')"
    _done="$_dest.complete"
    if [ ! -f "$_done" ]; then
      if ! python3 "$SAFE_EXTRACT" zip "$_zip" "$_dest"; then
        rm -rf "$_dest" "$_done"
        err "unsafe or corrupt bridge archive"
        return 1
      fi
      : > "$_done"
    fi
  done
  unset _zip _dest _done
}

install__provision_textractor() {
  local prefix="" bridge="stock" vdir="$VENDOR_DIR_DEFAULT" link=1
  while [ $# -gt 0 ]; do
    case "$1" in
      --prefix) prefix="${2:-}"; shift 2 ;;
      --bridge) bridge="${2:-stock}"; shift 2 ;;
      --vendor-dir) vdir="${2:-$VENDOR_DIR_DEFAULT}"; shift 2 ;;
      --no-link) link=0; shift ;;
      *) err "provision-textractor: unknown option $1"; return 2 ;;
    esac
  done
  if [ -z "$prefix" ]; then
    prefix="$(json_get_key "$HOME/.config/migaki/config.json" prefix "")"
    [ -n "$prefix" ] || prefix="$RUNTIME_DIR/prefixes/default"
  fi

  local HOME_DIR="${MIGAKI_TEXTTRACTOR_HOME:-$RUNTIME_DIR/textractor}"
  local CFG="$ROOT/translate/textractor-config"
  local ARCH SRC DST FIXED cand have_any=0
  for ARCH in x86 x64; do
    SRC="$vdir/textractor-full/$ARCH"
    [ -d "$SRC" ] || { warn "missing $SRC (skipping $ARCH)"; continue; }
    DST="$HOME_DIR/$ARCH"
    mkdir -p "$DST"
    cp -r "$SRC/." "$DST/"
    cp -f "$SRC/Textractor.exe" "$SRC/TextractorCLI.exe" "$SRC/texthook.dll" "$DST/"

    FIXED=""
    for cand in "$vdir/textractor_websocket_${ARCH}.fixed.dll" \
                "$vdir/bridge-fixed/textractor_websocket_${ARCH}.dll"; do
      [ -f "$cand" ] && { FIXED="$cand"; break; }
    done
    if [ "$bridge" = "fixed" ] && [ -n "$FIXED" ]; then
      cp -f "$FIXED" "$DST/textractor_websocket_${ARCH}.dll"
      cp -f "$FIXED" "$DST/textractor_websocket_${ARCH}.xdll"
    elif [ -f "$vdir/ws-${ARCH}/textractor_websocket_${ARCH}.dll" ]; then
      cp -f "$vdir/ws-${ARCH}/textractor_websocket_${ARCH}.dll" "$DST/textractor_websocket_${ARCH}.dll"
      cp -f "$vdir/ws-${ARCH}/textractor_websocket_${ARCH}.dll" "$DST/textractor_websocket_${ARCH}.xdll"
    else
      warn "no $ARCH bridge DLL in $vdir"
    fi

    if [ -f "$CFG/Textractor.ini" ] && [ ! -f "$DST/Textractor.ini" ]; then
      cp -f "$CFG/Textractor.ini" "$DST/Textractor.ini"
    fi
    printf 'textractor_websocket_%s>' "$ARCH" > "$DST/SavedExtensions.txt"
    have_any=1
    ok "Textractor $ARCH provisioned"
  done
  [ "$have_any" = "1" ] || { err "no Textractor arch provisioned"; return 1; }

  if [ "$link" = "1" ]; then
    local LNK="$prefix/drive_c/Textractor" f
    mkdir -p "$prefix/drive_c"
    if [ -d "$LNK" ] && [ ! -L "$LNK" ]; then
      for f in SavedHooks.txt SavedGames.txt SavedRegexFilters.txt Textractor.ini; do
        [ -f "$LNK/x86/$f" ] || continue
        [ "$f" = "Textractor.ini" ] && [ -f "$HOME_DIR/x86/$f" ] && continue
        cp -f "$LNK/x86/$f" "$HOME_DIR/x86/$f"
      done
      rm -rf "$LNK"
    fi
    rm -rf "$LNK"
    if ln -s "$HOME_DIR" "$LNK" 2>/dev/null; then
      note "linked $LNK -> $HOME_DIR"
    else
      mkdir -p "$LNK"
      cp -rn "$HOME_DIR/." "$LNK/"
    fi
  fi
}

run_hidden_mode() {
  case "$MODE" in
    fetch)
      local a=(--dir "$FETCH_DIR" --bridge "$HIDDEN_BRIDGE")
      [ "$FETCH_ALL" = "1" ] && a+=(--all)
      install__fetch_vendor "${a[@]}"
      ;;
    provision)
      [ -d "$PROV_VDIR/textractor-full/x86" ] || install__fetch_vendor --dir "$PROV_VDIR" --bridge "$HIDDEN_BRIDGE" || true
      local p=(--prefix "$PROV_PREFIX" --bridge "$HIDDEN_BRIDGE" --vendor-dir "$PROV_VDIR")
      [ "$PROV_LINK" = "0" ] && p+=(--no-link)
      install__provision_textractor "${p[@]}"
      ;;
    *) err "internal mode '$MODE' unknown"; return 1 ;;
  esac
}

# ===========================================================================
# Install steps
# ===========================================================================
missing=0
VKBASALT_ACTION=""
VKBASALT_HELPER=""
WANT_GUM_DEB=""
WANT_UMU_DEB=""
WANT_UMU_RPM=""

step_migrate() {
  [ "$CHECK_ONLY" = "1" ] || [ "$DRY_RUN" = "1" ] && return 0
  local moved=0 pair old new
  mkdir -p "$RUNTIME_DIR"
  for pair in \
    "$HOME/.config/anime4k:$HOME/.config/migaki" \
    "$HOME/.cache/anime4k:$HOME/.cache/migaki" \
    "$HOME/.local/lib/migaki/gamescope:$RUNTIME_DIR/gamescope" \
    "$HOME/.local/share/migaki/textractor:$RUNTIME_DIR/textractor" \
    "$HOME/.local/share/migaki/prefixes:$RUNTIME_DIR/prefixes" \
    "$HOME/.local/share/anime4k/textractor:$RUNTIME_DIR/textractor" \
    "$HOME/.local/share/anime4k/prefixes:$RUNTIME_DIR/prefixes"; do
    old="${pair%%:*}"; new="${pair#*:}"
    if [ -d "$old" ] && [ ! -e "$new" ]; then
      mkdir -p "$(dirname "$new")"
      mv "$old" "$new" && moved=1
    fi
  done
  if [ -d "$HOME/desktopapps/nwjs/nwjs/packagefiles" ] && [ ! -e "$RUNTIME_DIR/rpgmaker-linux/nwjs" ]; then
    mkdir -p "$RUNTIME_DIR/rpgmaker-linux"
    mv "$HOME/desktopapps/nwjs" "$RUNTIME_DIR/rpgmaker-linux/nwjs" && moved=1
    local rbin="$RUNTIME_DIR/rpgmaker-linux/nwjs/nwjs/packagefiles/nwjsstart-cicpoffs.sh"
    [ -f "$rbin" ] && sed -i "s|^default_dir=.*|default_dir=\"$RUNTIME_DIR/rpgmaker-linux\"|" "$rbin"
    rmdir "$HOME/desktopapps" 2>/dev/null || true
  fi
  rmdir "$HOME/.local/lib/migaki" "$HOME/.local/share/migaki" 2>/dev/null || true
  if [ -d "$HOME/gamescope-migaki-src" ] && [ -x "$RUNTIME_DIR/gamescope/bin/gamescope" ]; then
    rm -rf "$HOME/gamescope-migaki-src"
    ok "removed leftover ~/gamescope-migaki-src build tree"
  fi
  local sdir="$HOME/.local/share/vkBasalt"
  if [ -f "$sdir/.anime4k-installed" ] && [ ! -f "$sdir/.migaki-installed" ]; then
    mv "$sdir/.anime4k-installed" "$sdir/.migaki-installed" && moved=1
  fi
  [ "$moved" = "1" ] && ok "migrated runtime data into $RUNTIME_DIR"
  return 0
}

step_deps() {
  step "Core dependencies"
  local tool pkgs arch_p deb_p fed_p p rest present_tools=()
  while IFS=: read -r tool pkgs; do
    tool="${tool//[[:space:]]/}"
    [ -z "$tool" ] && continue
    if command -v "$tool" >/dev/null 2>&1; then
      present_tools+=("$tool")
      continue
    fi
    miss "$tool"
    missing=1
    [ "$CHECK_ONLY" = "1" ] && continue
    arch_p="${pkgs%%|*}"; rest="${pkgs#*|}"; deb_p="${rest%%|*}"; fed_p="${rest##*|}"
    p="$(pm_col "$arch_p" "$deb_p" "$fed_p")"
    case "$p" in
      "@gum") [ "$PM" = "deb" ] && WANT_GUM_DEB=1 || add_pkg gum ;;
      "@glxinfo")
        case "$PM" in
          arch|deb) add_pkg mesa-utils ;;
          fed) pkg_available glx-utils && add_pkg glx-utils || { pkg_available mesa-demos && add_pkg mesa-demos || add_note "glxinfo"; } ;;
          *) add_note "glxinfo (mesa-utils / mesa-demos)" ;;
        esac ;;
      "@pip:"*) add_pip "${p#@pip:}" ;;
      ""|"-") add_note "$tool (see requirements.md)" ;;
      *) add_pkg $p ;;
    esac
  done <<< "$DEPS"
  [ "${#present_tools[@]}" -gt 0 ] && ok "tools: ${present_tools[*]}"

  local mod label a
  _pyimport() {
    mod="$1"; label="$2"
    if python3 -c "import $mod" 2>/dev/null; then ok "$label"; return 0; fi
    miss "$label"; missing=1
    [ "$CHECK_ONLY" = "1" ] && return 0
    a="$(pm_col "$3" "$4" "$5")"; [ -n "$a" ] && add_pkg $a
  }
  _pyimport websocket "python-websocket-client" python-websocket-client python3-websocket python3-websocket-client
  _pyimport requests  "python-requests"         python-requests python3-requests python-requests
  unset -f _pyimport

  if ldconfig -p 2>/dev/null | grep -q 'libXmu\.so\.6'; then
    ok "libXmu (native Ren'Py GL)"
  elif [ "$CHECK_ONLY" = "0" ]; then
    case "$PM" in
      arch) add_pkg libxmu ;;
      deb)  add_pkg libxmu6 ;;
      fed)  add_pkg libXmu ;;
      *)    add_note "libXmu (native Ren'Py GL)" ;;
    esac
  fi

  if chromium_any_present; then
    ok "Chromium browser (DeepL CDP)"
  else
    miss "Chromium browser (DeepL CDP)"; missing=1
    if [ "$CHECK_ONLY" = "0" ]; then
      case "$PM" in
        arch|fed) add_pkg chromium ;;
        deb) grep -qi ubuntu "$OS_RELEASE" 2>/dev/null \
               && add_note "Chromium/Brave (.deb — Ubuntu snap lacks CDP)" \
               || add_pkg chromium ;;
        *) add_note "Chromium browser" ;;
      esac
    fi
  fi
}

step_gui_deps() {
  step "Qt Quick GUI & Textbox dependencies"
  local gui_tool
  for gui_tool in cmake g++; do
    if command -v "$gui_tool" >/dev/null 2>&1; then
      ok "$gui_tool"
    else
      miss "$gui_tool"; missing=1
      if [ "$CHECK_ONLY" = "0" ]; then
        case "$PM" in
          arch) [ "$gui_tool" = "cmake" ] && add_pkg cmake || add_pkg base-devel ;;
          deb)  [ "$gui_tool" = "cmake" ] && add_pkg cmake || add_pkg build-essential ;;
          fed)  [ "$gui_tool" = "cmake" ] && add_pkg cmake || add_pkg gcc-c++ ;;
          *)    add_note "$gui_tool" ;;
        esac
      fi
    fi
  done

  if [ -f /usr/lib/cmake/Qt6/Qt6Config.cmake ] \
     || [ -f /usr/lib64/cmake/Qt6/Qt6Config.cmake ] \
     || [ -f /usr/lib/x86_64-linux-gnu/cmake/Qt6/Qt6Config.cmake ] \
     || command -v qmake6 >/dev/null 2>&1; then
    ok "Qt6 development packages (Base / Quick / SVG / Wayland)"
  else
    miss "Qt6 development packages"; missing=1
    if [ "$CHECK_ONLY" = "0" ]; then
      case "$PM" in
        arch) add_pkg qt6-base qt6-declarative qt6-svg qt6-wayland ;;
        deb)  for m in qt6-base-dev qt6-declarative-dev libqt6svg6-dev qt6-wayland \
                       qml6-module-qtquick qml6-module-qtquick-controls \
                       qml6-module-qtquick-layouts qml6-module-qtquick-templates \
                       qml6-module-qtquick-window; do
                pkg_available "$m" && add_pkg "$m"
              done ;;
        fed)  add_pkg qt6-qtbase-devel qt6-qtdeclarative-devel qt6-qtsvg-devel qt6-qtwayland ;;
        *)    add_note "Qt6 base/declarative/svg/wayland dev packages" ;;
      esac
    fi
  fi

  if [ -f "$ROOT/translate/qml/Textbox.qml" ]; then
    if python3 -c "import PySide6" 2>/dev/null; then
      ok "PySide6 (translation textbox)"
    else
      note "PySide6 absent — needed only for the live translation textbox"
      if [ "$CHECK_ONLY" = "0" ]; then
        case "$PM" in
          arch) add_pkg pyside6 ;;
          deb|fed) add_pip PySide6; add_pkg python3-pip ;;
          *) add_note "PySide6 (pip install PySide6)" ;;
        esac
      fi
    fi
  fi

  if [ "${#PIP_PKGS[@]}" -gt 0 ] && [ "$CHECK_ONLY" = "0" ]; then
    case "$PM" in deb|fed) add_pkg python3-pip ;; esac
  fi
}

step_runtime_deps() {
  step "Runners & filter runtime (umu, vkBasalt, gamescope deps)"
  # umu-launcher
  if command -v umu-run >/dev/null 2>&1; then
    ok "umu-run"
  elif [ "$CHECK_ONLY" = "1" ]; then
    miss "umu-run (proton runner will not work; see requirements.md)"
    missing=1
  else
    miss "umu-run"
    case "$PM" in
      arch)
        if pacman -Si umu-launcher >/dev/null 2>&1; then
          add_pkg umu-launcher
          local present=0 p prov
          for p in lib32-nvidia-utils lib32-vulkan-radeon lib32-vulkan-intel lib32-vulkan-nouveau lib32-vulkan-swrast; do
            pacman -Q "$p" >/dev/null 2>&1 && { present=1; break; }
          done
          if [ "$present" = "0" ]; then
            prov="$(lib32_provider_pkg)"
            [ -n "$prov" ] && add_pkg "$prov" || add_note "lib32-vulkan-driver provider"
          fi
        else
          add_note "umu-launcher (enable [multilib] in /etc/pacman.conf)"
        fi ;;
      deb) WANT_UMU_DEB=1 ;;
      fed) WANT_UMU_RPM=1 ;;
      *)   add_note "umu-launcher (https://github.com/Open-Wine-Components/umu-launcher)" ;;
    esac
  fi

  # vkBasalt
  if vkbasalt_layer_present; then
    ok "vkBasalt layer registered"
  elif [ "$CHECK_ONLY" = "1" ]; then
    note "vkBasalt layer not found"
  elif [ "$PM" = "arch" ]; then
    local vh=""
    command -v yay >/dev/null 2>&1 && vh=yay
    [ -z "$vh" ] && command -v paru >/dev/null 2>&1 && vh=paru
    if [ -n "$vh" ] && "$vh" -Si vkbasalt >/dev/null 2>&1; then
      VKBASALT_ACTION="aur"; VKBASALT_HELPER="$vh"
      note "vkBasalt queued via $vh (AUR)"
    else
      VKBASALT_ACTION="source"
      add_pkg meson ninja glslang spirv-headers vulkan-headers pkgconf gcc libx11
      note "vkBasalt queued for source build (~/.local)"
    fi
  else
    if { [ "$PM" = "deb" ] && pkg_available vkbasalt && add_pkg vkbasalt; } \
       || { [ "$PM" = "fed" ] && pkg_available vkBasalt && add_pkg vkBasalt; }; then
      note "vkBasalt queued from distro repo"
    else
      VKBASALT_ACTION="source"
      case "$PM" in
        deb) add_pkg meson ninja-build glslang-tools spirv-headers libvulkan-dev libx11-dev pkg-config build-essential ;;
        fed) add_pkg meson ninja-build glslang spirv-headers vulkan-headers libX11-devel pkgconf gcc gcc-c++ ;;
      esac
    fi
  fi

  # gamescope build deps (only when not yet installed at pinned commit)
  if ! gamescope_installed && [ "$CHECK_ONLY" = "0" ]; then
    local pkgs p
    case "$PM" in
      arch) pkgs="meson ninja glslang vulkan-headers pkgconf gcc cmake libxres wayland wayland-protocols libdisplay-info libliftoff libeis sdl2 libxcomposite libxdamage libxrender libxtst libxxf86vm libcap stb glm hwdata luajit pipewire" ;;
      deb)  pkgs="meson ninja-build glslang-tools libvulkan-dev pkg-config build-essential cmake libxres-dev libwayland-dev wayland-protocols libdisplay-info-dev libliftoff-dev libeis-dev libsdl2-dev libxcomposite-dev libxdamage-dev libxrender-dev libxtst-dev libxxf86vm-dev libcap-dev libstb-dev libglm-dev hwdata libluajit-5.1-dev libpipewire-0.3-dev" ;;
      fed)  pkgs="meson ninja-build glslang vulkan-headers pkgconf gcc gcc-c++ cmake libXres-devel wayland-devel wayland-protocols-devel libdisplay-info-devel libliftoff-devel libeis-devel SDL2-devel libXcomposite-devel libXdamage-devel libXrender-devel libXtst-devel libXxf86vm-devel libcap-devel stb-devel glm-devel hwdata luajit-devel pipewire-devel" ;;
      *)    pkgs=""; add_note "gamescope build deps (see gamescope/README.md)" ;;
    esac
    for p in $pkgs; do
      pkg_available "$p" && add_pkg "$p" || true
    done
  fi
}

gamescope_sha() { awk 'NR==1 { print $3 }' "$ROOT/gamescope/base.txt" 2>/dev/null; }
gamescope_installed() {
  local v="$RUNTIME_DIR/gamescope/VERSION"
  [ -f "$v" ] || v="$HOME/.local/lib/migaki/gamescope/VERSION"
  [ -f "$v" ] && [ "$(cat "$v" 2>/dev/null)" = "$(gamescope_sha)" ]
}

confirm_and_install_packages() {
  [ "$CHECK_ONLY" = "0" ] || return 0
  local want_assets=0
  { [ -n "$WANT_GUM_DEB" ] || [ -n "$WANT_UMU_DEB" ] || [ -n "$WANT_UMU_RPM" ]; } && want_assets=1
  if [ "${#PKGS[@]}" -eq 0 ] && [ "${#PIP_PKGS[@]}" -eq 0 ] && [ "$want_assets" = "0" ] && [ -z "$VKBASALT_ACTION" ]; then
    return 0
  fi

  local heading="Packages to install"
  [ "$DRY_RUN" = "1" ] && heading="Dry-run plan"
  box_start "${heading}${PM_NAME:+ ($PM_NAME)}"
  [ "${#PKGS[@]}" -gt 0 ] && box_line "repo: ${PKGS[*]}"
  [ -n "$WANT_GUM_DEB" ] && box_line "release: gum (.deb)"
  [ -n "$WANT_UMU_DEB" ] && box_line "release: umu-launcher (.deb)"
  [ -n "$WANT_UMU_RPM" ] && box_line "release: umu-launcher (.rpm)"
  [ "${#PIP_PKGS[@]}" -gt 0 ] && box_line "pip: ${PIP_PKGS[*]}"
  [ "$VKBASALT_ACTION" = "aur" ] && box_line "AUR: vkbasalt (via $VKBASALT_HELPER)"
  [ "$VKBASALT_ACTION" = "source" ] && box_line "source: vkBasalt -> ~/.local"
  box_end

  [ "$DRY_RUN" = "1" ] && return 0
  confirm "Install these packages?" || { note "skipped package transaction"; return 0; }

  local tmp; tmp="$(mktemp -d)"
  command -v curl >/dev/null 2>&1 || pm_install_batch curl || true
  if [ -n "$WANT_GUM_DEB" ]; then
    local a="" sha="${GUM_DEB_SHA256:-}"
    if [ -n "$sha" ] && a="$(fetch_latest_asset charmbracelet/gum 'gum_[0-9.]+_amd64\.deb')" \
       && download_asset charmbracelet/gum "$a" "$tmp" "$sha"; then
      PKG_FILES+=("$tmp/$a")
    else
      add_note "gum (.deb from release requires GUM_DEB_SHA256; install manually or via distro package)"
    fi
  fi
  if [ -n "$WANT_UMU_DEB" ]; then
    local sfx re a sha="${UMU_DEB_SHA256:-}"; sfx="$(umu_deb_suffix)"
    if [ -n "$sha" ]; then
      for re in "python3-umu-launcher_[^\"']*_amd64_${sfx}\.deb" "umu-launcher_[^\"']*_all_${sfx}\.deb"; do
        a="$(fetch_latest_asset Open-Wine-Components/umu-launcher "$re")" || continue
        download_asset Open-Wine-Components/umu-launcher "$a" "$tmp" "$sha" && PKG_FILES+=("$tmp/$a")
      done
    else
      add_note "umu-launcher (.deb from release requires UMU_DEB_SHA256; install manually or from your distro)"
    fi
  fi
  if [ -n "$WANT_UMU_RPM" ]; then
    local ver a sha="${UMU_RPM_SHA256:-}"; ver="$(fedora_major)"
    if [ -n "$sha" ]; then
      a="$(fetch_latest_asset Open-Wine-Components/umu-launcher "umu-launcher-[^\"']*\.fc${ver}\.[^\"']*\.rpm")" || true
      [ -n "$a" ] && download_asset Open-Wine-Components/umu-launcher "$a" "$tmp" "$sha" && PKG_FILES+=("$tmp/$a")
    else
      add_note "umu-launcher (.rpm from release requires UMU_RPM_SHA256; install manually or from your distro)"
    fi
  fi

  pm_update
  if [ "${#PKGS[@]}" -gt 0 ] || [ "${#PKG_FILES[@]}" -gt 0 ]; then
    pm_install_batch "${PKGS[@]}" "${PKG_FILES[@]}" || warn "package install reported errors"
  fi
  local p
  for p in "${PIP_PKGS[@]}"; do
    python3 -m pip install --user "$p" 2>/dev/null \
      || python3 -m pip install --user --break-system-packages "$p" 2>/dev/null \
      || warn "pip install $p failed"
  done
  rm -rf "$tmp"
}

step_gui_build() {
  step "Build native Qt Quick GUI"
  [ -f "$ROOT/gui/CMakeLists.txt" ] || { note "gui/CMakeLists.txt missing"; return 0; }
  if [ "$CHECK_ONLY" = "1" ]; then
    GUI_BIN="$(gui_binary_path || true)"
    [ -n "$GUI_BIN" ] && ok "GUI ready: $GUI_BIN" || note "GUI not compiled yet (run ./install.sh)"
    return 0
  fi
  if [ "$DRY_RUN" = "1" ]; then
    note "would build gui/ via CMake into gui/build/migaki-gui"
    return 0
  fi
  if ! command -v cmake >/dev/null 2>&1; then
    warn "cmake missing — skipping GUI build"
    missing=1
    return 0
  fi
  if run_logged "Compiling Qt Quick GUI (CMake)" bash -c \
    "cmake -S '$ROOT/gui' -B '$ROOT/gui/build' -DCMAKE_BUILD_TYPE=Release && cmake --build '$ROOT/gui/build' -j\$(nproc 2>/dev/null || echo 4)"; then
    GUI_BIN="$(gui_binary_path || true)"
  else
    warn "GUI build failed — TUI still works"
    missing=1
  fi
}

step_vkbasalt_build() {
  step "vkBasalt layer"
  if vkbasalt_layer_present; then ok "vkBasalt ready"; return 0; fi
  if [ "$CHECK_ONLY" = "1" ]; then note "vkBasalt not installed"; return 0; fi
  if [ "$DRY_RUN" = "1" ]; then note "vkBasalt would be installed"; return 0; fi
  [ -n "$VKBASALT_ACTION" ] || return 0

  if [ "$VKBASALT_ACTION" = "aur" ]; then
    "$VKBASALT_HELPER" -S --needed --noconfirm --answerclean None --answerdiff None vkbasalt \
      || { warn "AUR install failed — falling back to source build"; VKBASALT_ACTION="source"; }
  fi
  if ! vkbasalt_layer_present && [ "$VKBASALT_ACTION" = "source" ]; then
    local vbdir; vbdir="$(mktemp -d)"
    if run_logged "Building vkBasalt from source (~/.local)" bash -c "
      set -e
      git clone --depth 1 --recurse-submodules https://github.com/DadSchoorse/vkBasalt.git '$vbdir/vkbasalt'
      export PATH=\"\$HOME/.local/bin:\$PATH\"
      meson setup '$vbdir/vkbasalt/build' '$vbdir/vkbasalt' --prefix=\"\$HOME/.local\"
      ninja -C '$vbdir/vkbasalt/build'
      meson install -C '$vbdir/vkbasalt/build'
    "; then
      local vklib="$HOME/.local/lib/libvkbasalt.so"
      local vkjson="$HOME/.local/share/vulkan/implicit_layer.d/vkBasalt.json"
      [ -f "$vkjson" ] && [ -f "$vklib" ] && sed -i -e "s|\"library_path\": *\"[^\"]*\"|\"library_path\": \"$vklib\"|" "$vkjson"
      mkdir -p "$HOME/.local/share/vkBasalt" "$HOME/.config/migaki"
      touch "$HOME/.local/share/vkBasalt/.migaki-installed"
      config_set_key layer_dir "$HOME/.local/share/vulkan/implicit_layer.d"
      ok "vkBasalt installed to ~/.local"
    else
      warn "vkBasalt source build failed"
    fi
    rm -rf "$vbdir"
  fi
}

step_gamescope() {
  step "Gamescope (CuNNy 2x upscaler)"
  if gamescope_installed; then
    local vfile="$RUNTIME_DIR/gamescope/VERSION"
    [ -f "$vfile" ] || vfile="$HOME/.local/lib/migaki/gamescope/VERSION"
    ok "gamescope $(cat "$vfile" 2>/dev/null | cut -c1-10) installed ($RUNTIME_DIR/gamescope)"
    return 0
  fi
  [ "$CHECK_ONLY" = "1" ] && { note "gamescope not installed (optional 2x upscale)"; return 0; }
  [ "$DRY_RUN" = "1" ] && { note "would build gamescope + CuNNy into $RUNTIME_DIR/gamescope (temp source auto-cleaned)"; return 0; }

  if ! confirm "Build gamescope with CuNNy 2x upscalers (~2 min compile)?"; then
    note "skipped gamescope (re-run install.sh anytime)"
    return 0
  fi
  if run_logged "Building gamescope + CuNNy filters" \
    bash "$ROOT/gamescope/build.sh" --prefix "$RUNTIME_DIR/gamescope"; then
    :
  else
    warn "gamescope build failed — games still launch with vkBasalt shaders"
  fi
}

install_cachyos_proton() {
  local dest="$1" tag asset base v3="" tmp sha src
  tag="$(gh_latest_tag CachyOS/proton-cachyos)"
  [ -n "$tag" ] || return 1
  if grep -q avx2 /proc/cpuinfo 2>/dev/null && grep -q bmi2 /proc/cpuinfo 2>/dev/null; then v3="_v3"; fi
  asset="proton-${tag}-x86_64${v3}.tar.xz"
  base="https://github.com/CachyOS/proton-cachyos/releases/download/${tag}"
  if ! curl -sfI --max-time 30 -o /dev/null "$base/$asset" 2>/dev/null; then
    asset="$(curl -sL --max-time 30 \
      "https://github.com/CachyOS/proton-cachyos/releases/expanded_assets/${tag}" \
      | grep -oE "proton-cachyos-[0-9][^\"'/ ]*x86_64${v3}\.tar\.xz" | sort -u | tail -n1)"
    [ -n "$asset" ] || return 1
  fi
  tmp="$(mktemp -d)"
  curl -L -C - --retry 5 --retry-all-errors --speed-limit 10240 --speed-time 30 \
    -o "$tmp/$asset" "$base/$asset" || { rm -rf "$tmp"; return 1; }
  sha="${asset%.tar.*}.sha512sum"
  curl -fsSL --max-time 60 -o "$tmp/$sha" "$base/$sha" || { warn "proton checksum unavailable: $sha"; rm -rf "$tmp"; return 1; }
  ( cd "$tmp" && sha512sum -c "$sha" ) || { rm -rf "$tmp"; return 1; }
  python3 "$SAFE_EXTRACT" tar "$tmp/$asset" "$tmp" || { rm -rf "$tmp"; return 1; }
  src="$(find "$tmp" -maxdepth 2 -name proton -type f | head -n 1)"
  [ -n "$src" ] || { rm -rf "$tmp"; return 1; }
  mkdir -p "$(dirname "$dest")"
  rm -rf "$dest"
  mv "$(dirname "$src")" "$dest"
  rm -rf "$tmp"
  [ -x "$dest/proton" ]
}

step_proton() {
  step "Proton (verified build)"
  local name="Proton-CachyOS Latest"
  local dest="$RUNTIME_DIR/proton/$name"
  local steam_dest="$HOME/.local/share/Steam/compatibilitytools.d/$name"
  if [ -x "$dest/proton" ]; then
    ok "$name ($dest)"
  elif [ -x "$steam_dest/proton" ]; then
    ok "$name ($steam_dest)"
  elif [ "$CHECK_ONLY" = "1" ] || [ "$DRY_RUN" = "1" ]; then
    note "$name not installed (umu falls back to UMU-Proton)"
  elif confirm "Install $name into runtime/proton (~1 GB download)?"; then
    if run_logged "Downloading & extracting $name" install_cachyos_proton "$dest"; then
      json_set_key "$HOME/.config/migaki/config.json" proton "$dest" 1
    else
      warn "$name install failed — umu will auto-fetch UMU-Proton on first launch"
    fi
  else
    note "skipped (umu auto-fetches UMU-Proton)"
  fi
}

step_rpgmaker() {
  step "RPG Maker runner"
  local rpg_base="$RUNTIME_DIR/rpgmaker-linux"
  local rpg_bin="$rpg_base/nwjs/nwjs/packagefiles/nwjsstart-cicpoffs.sh"
  if [ -x "$rpg_bin" ]; then
    ok "rpgmaker-linux ($("$rpg_bin" --version 2>/dev/null | head -n 1)) in runtime/rpgmaker-linux"
  elif command -v rpgmaker-linux >/dev/null 2>&1; then
    ok "rpgmaker-linux ($(rpgmaker-linux --version 2>/dev/null | head -n 1))"
  elif [ "$CHECK_ONLY" = "1" ] || [ "$DRY_RUN" = "1" ]; then
    note "rpgmaker-linux not installed (optional; installs to $rpg_base)"
  elif confirm "Install rpgmaker-linux into runtime/rpgmaker-linux (NW.js runtime for MV/MZ)?"; then
    local arch ver tarball rurl rdir sha
    arch="$(uname -m | sed -e 's/armv7l/armhf/g')"
    ver="${RPGMAKER_VERSION:-1.1.9}"
    tarball="rpgmakerlinux-${arch}-v${ver}.tar.gz"
    rurl="https://github.com/bakustarver/rpgmakermlinux-cicpoffs/releases/download/v${ver}/${tarball}"
    sha="${RPGMAKER_SHA256:-}"
    if [ -z "$sha" ]; then
      warn "rpgmaker-linux needs a pinned SHA-256 (set RPGMAKER_SHA256 if you have verified the release); skipping"
      add_note "rpgmaker-linux manual install: download $rurl, verify its checksum, extract into runtime/rpgmaker-linux"
    else
      rdir="$(mktemp -d)"
      if run_logged "Installing rpgmaker-linux v${ver} into runtime/rpgmaker-linux" bash -c "
        set -e
        curl -fL --retry 3 -o '$rdir/$tarball' '$rurl'
        [ \"\$(sha256sum '$rdir/$tarball' | cut -d' ' -f1)\" = '$sha' ] || { echo 'checksum mismatch' >&2; exit 1; }
        python3 '$SAFE_EXTRACT' tar '$rdir/$tarball' '$rdir'
        sub=\$(find '$rdir' -maxdepth 1 -mindepth 1 -type d | head -n 1)
        rm -rf '$rpg_base/nwjs'
        mkdir -p '$rpg_base/nwjs'
        cp -a \"\$sub\"/. '$rpg_base/nwjs/'
        sed -i 's|^default_dir=.*|default_dir=\"$rpg_base\"|' '$rpg_bin'
        chmod +x '$rpg_bin'
      "; then
        :
      else
        warn "rpgmaker-linux install failed"
      fi
      rm -rf "$rdir"
    fi
  else
    note "skipped"
  fi
}

step_shaders_and_config() {
  step "Shaders & config"
  if [ "$CHECK_ONLY" = "1" ] || [ "$DRY_RUN" = "1" ]; then
    ok "10 Restore variants + 3 Clear presets in $ROOT/shaders"
    return 0
  fi
  mkdir -p "$HOME/.config/migaki"
  ok "shaders served in-place from $ROOT/shaders"

  if [ ! -f "$HOME/.config/migaki/config.json" ]; then
    echo '{"_note":"optional overrides: prefix, proton, layer_dir, shader_dir, wow64"}' > "$HOME/.config/migaki/config.json"
    ok "seeded ~/.config/migaki/config.json"
  else
    ok "kept existing ~/.config/migaki/config.json"
  fi
  [ -f "$ROOT/translate/textbox.py" ] && [ ! -x "$ROOT/translate/textbox.py" ] && chmod +x "$ROOT/translate/textbox.py" || true
}

step_translation() {
  step "VN Translation (Textractor + DeepL)"
  [ "$CHECK_ONLY" = "1" ] || [ "$DRY_RUN" = "1" ] && { note "translation setup ready"; return 0; }
  [ ! -f "$ROOT/translate/config.json" ] && [ -f "$ROOT/translate/config.json.sample" ] \
    && cp "$ROOT/translate/config.json.sample" "$ROOT/translate/config.json"
  [ ! -f "$ROOT/translate/translate.json" ] && [ -f "$ROOT/translate/translate.json.sample" ] \
    && cp "$ROOT/translate/translate.json.sample" "$ROOT/translate/translate.json"

  local cfg_browser
  cfg_browser="$(json_get_key "$ROOT/translate/config.json" brave_bin "")"
  if chromium_is "$cfg_browser"; then
    ok "CDP browser: $cfg_browser"
  elif pick_chromium; then
    translate_set_key brave_bin "$TRANSLATE_BROWSER_PICK"
    ok "CDP browser: $TRANSLATE_BROWSER_PICK"
  else
    warn "no Chromium browser detected for DeepL automation"
  fi

  TRANSLATE_BRIDGE="${TRANSLATE_BRIDGE:-fixed}"
  if confirm "Provision Textractor + websocket bridge?"; then
    if run_logged "Provisioning Textractor ($TRANSLATE_BRIDGE bridge)" bash -c "
      set -e
      bash '$ROOT/install.sh' --fetch-vendor --bridge '$TRANSLATE_BRIDGE'
      bash '$ROOT/install.sh' --provision-textractor --bridge '$TRANSLATE_BRIDGE'
    "; then
      :
    else
      warn "Textractor provisioning failed (re-run install.sh to retry)"
    fi
  else
    note "skipped"
  fi
}

step_top() {
  step "Textbox always-on-top"
  local wayland=0 desk
  case "${XDG_SESSION_TYPE:-}" in wayland) wayland=1 ;; esac
  [ -n "${WAYLAND_DISPLAY:-}" ] && wayland=1
  desk="$(printf '%s' "${XDG_CURRENT_DESKTOP:-${XDG_SESSION_DESKTOP:-}}" | tr '[:lower:]' '[:upper:]')"
  if [ "$wayland" = "0" ]; then
    ok "X11 keep-above (native)"
    return 0
  fi
  case "$desk" in
    *HYPRLAND*)
      command -v hyprctl >/dev/null 2>&1 && ok "Hyprland (hyprctl pin)" || warn "hyprctl not found" ;;
    *KDE*)
      { command -v qdbus6 >/dev/null 2>&1 || command -v qdbus >/dev/null 2>&1; } \
        && ok "KDE KWin (qdbus)" || warn "qdbus not found" ;;
    *GNOME*)
      local src="$ROOT/translate/gnome-extension/vn-textbox-top@migaki"
      local dst="$HOME/.local/share/gnome-shell/extensions/vn-textbox-top@migaki"
      if [ "$CHECK_ONLY" = "0" ] && [ "$DRY_RUN" = "0" ] && [ -d "$src" ] && command -v gnome-extensions >/dev/null 2>&1; then
        rm -rf "$HOME/.local/share/gnome-shell/extensions/vn-textbox-top@anime4k"
        mkdir -p "$dst"
        cp -f "$src/metadata.json" "$src/extension.js" "$dst/"
        gnome-extensions enable vn-textbox-top@migaki 2>/dev/null || true
        ok "GNOME Shell extension installed"
      else
        note "GNOME Wayland extension available in translate/gnome-extension/"
      fi ;;
    *)
      note "compositor keep-above unavailable (Float still works)" ;;
  esac
}

step_symlinks() {
  step "Commands & PATH"
  [ "$SYMLINK" = "1" ] || { note "skipped (--no-symlink)"; return 0; }
  if [ "$CHECK_ONLY" = "1" ]; then
    [ -x "$HOME/.local/bin/migaki-gui" ] && ok "migaki-gui installed in ~/.local/bin" || note "migaki-gui not linked in ~/.local/bin"
    return 0
  fi
  [ "$DRY_RUN" = "1" ] && { note "would link migaki + migaki-gui into ~/.local/bin"; return 0; }

  mkdir -p "$HOME/.local/bin"
  rm -f "$HOME/.local/bin/anime4k" "$HOME/.local/bin/anime4k-gui" "$HOME/.local/bin/vn-textbox-qml"
  ln -sf "$ROOT/scripts/migaki" "$HOME/.local/bin/migaki"

  GUI_BIN="$(gui_binary_path || true)"
  if [ -n "$GUI_BIN" ]; then
    rm -f "$HOME/.local/bin/migaki-gui"
    cat > "$HOME/.local/bin/migaki-gui" <<EOF2
#!/bin/sh
# Generated by migaki's install.sh — pins the checkout root for the Qt Quick GUI.
MIGAKI_ROOT="$ROOT" exec "$GUI_BIN" "\$@"
EOF2
    chmod +x "$HOME/.local/bin/migaki-gui"
    ok "migaki, migaki-gui -> ~/.local/bin/"
  else
    ok "migaki -> ~/.local/bin/ (GUI not built)"
  fi

  if [ -d "$ROOT/translate" ]; then
    ln -sf "$ROOT/translate/vn-launch.sh" "$HOME/.local/bin/vn-launch"
    ln -sf "$ROOT/translate/textbox.py" "$HOME/.local/bin/vn-textbox"
    ln -sf "$ROOT/translate/vn_translate.py" "$HOME/.local/bin/vn-translate"
    ok "vn-launch, vn-textbox, vn-translate -> ~/.local/bin/"
  fi
  if [ -x "$RUNTIME_DIR/rpgmaker-linux/nwjs/nwjs/packagefiles/nwjsstart-cicpoffs.sh" ]; then
    ln -sf "$RUNTIME_DIR/rpgmaker-linux/nwjs/nwjs/packagefiles/nwjsstart-cicpoffs.sh" "$HOME/.local/bin/rpgmaker-linux"
    ok "rpgmaker-linux -> ~/.local/bin/"
  fi

  case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *)
      local rc
      for rc in "$HOME/.bashrc" "$HOME/.zshrc"; do
        if [ -f "$rc" ] && ! grep -q '\.local/bin' "$rc"; then
          printf '\n# added by migaki-linux install.sh\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$rc"
          note "added ~/.local/bin to $rc"
        fi
      done ;;
  esac
}

step_desktop_entries() {
  step "Desktop launcher & icons"
  [ "$DESKTOP" = "1" ] || { note "skipped (--no-desktop)"; return 0; }
  if [ "$CHECK_ONLY" = "1" ]; then
    [ -f "$HOME/.local/share/applications/migaki-gui.desktop" ] && ok "migaki-gui.desktop installed" || note "migaki-gui.desktop not installed"
    return 0
  fi
  [ "$DRY_RUN" = "1" ] && { note "would install migaki-gui.desktop + hicolor icons"; return 0; }

  mkdir -p "$HOME/.local/share/applications"
  rm -f "$HOME/.local/share/applications/anime4k.desktop" \
        "$HOME/.local/share/applications/anime4k-gui.desktop" \
        "$HOME/.local/share/pixmaps/anime4k.png" \
        "$HOME/.local/share/icons/hicolor/scalable/apps/anime4k.svg"

  local gui_exec=""
  [ -x "$HOME/.local/bin/migaki-gui" ] && gui_exec="$HOME/.local/bin/migaki-gui" || gui_exec="$(gui_binary_path || true)"
  if [ -n "$gui_exec" ]; then
    cat > "$HOME/.local/share/applications/migaki-gui.desktop" <<EOF2
[Desktop Entry]
Name=Migaki
Name[pt_BR]=Migaki
Comment=Launch games with real-time Anime4K restoration, 2x upscaling, and runner tools
Comment[pt_BR]=Inicie jogos com restauração Anime4K, upscale 2x e ferramentas por engine
Exec=$gui_exec
Icon=migaki
Terminal=false
Type=Application
Categories=Game;
StartupNotify=true
StartupWMClass=migaki-gui
EOF2
  fi

  local s src
  if [ -d "$ROOT/assets/icons/png" ]; then
    for s in 16 24 32 48 64 128 256; do
      src="$ROOT/assets/icons/png/migaki-$s.png"
      [ -f "$src" ] && install -Dm644 "$src" "$HOME/.local/share/icons/hicolor/${s}x${s}/apps/migaki.png"
    done
    [ -f "$ROOT/assets/icons/png/migaki-256.png" ] && install -Dm644 "$ROOT/assets/icons/png/migaki-256.png" "$HOME/.local/share/pixmaps/migaki.png"
  fi
  if [ ! -L "$HOME/.local/share/icons/hicolor/scalable/apps/migaki.svg" ]; then
    if [ -f "$ROOT/gui/src/migaki.svg" ]; then
      install -Dm644 "$ROOT/gui/src/migaki.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/migaki.svg"
    elif [ -f "$ROOT/assets/icons/migaki.svg" ]; then
      install -Dm644 "$ROOT/assets/icons/migaki.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/migaki.svg"
    fi
  fi

  command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
  command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
  ok "desktop entry + icons installed"
}

# ===========================================================================
# Main
# ===========================================================================
main() {
  local mode_str="Installer · ${PM_NAME:-manual packages}"
  [ "$CHECK_ONLY" = "1" ] && mode_str="Audit mode (--check-only, no changes)"
  [ "$DRY_RUN" = "1" ] && mode_str="Dry-run mode (no changes)"
  banner "$mode_str"

  step_migrate
  step_deps
  step_gui_deps
  step_runtime_deps
  confirm_and_install_packages
  step_gui_build
  step_vkbasalt_build
  step_gamescope
  step_proton
  step_rpgmaker
  step_shaders_and_config
  step_translation
  step_top
  step_symlinks
  step_desktop_entries

  if [ "${#NOTES[@]}" -gt 0 ]; then
    box_start "Manual notes"
    local n
    for n in "${NOTES[@]}"; do box_line "· $n"; done
    box_end
  fi

  if [ "$CHECK_ONLY" = "1" ]; then
    printf '\n'
    if [ "$missing" = "0" ]; then ok "all required tools present."; exit 0; fi
    err "missing required tools (see above)."; exit 1
  fi
  if [ "$DRY_RUN" = "1" ]; then
    printf '\n'
    ok "dry run complete (no changes made)."
    exit 0
  fi

  box_start "Install complete"
  box_line "${C_ACCENT}migaki-gui${C_RESET}      Native Qt Quick launcher (also in Super+Space)"
  box_line "${C_ACCENT}migaki${C_RESET}          Terminal UI"
  box_line "${C_ACCENT}migaki doctor${C_RESET}   Verify shaders, Vulkan layer, runners & GUI"
  box_line "${C_DIM}Log: $LOG_FILE${C_RESET}"
  box_end
  printf '\n'
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  if [ "$MODE" = "gui-only" ]; then
    STEP_TOTAL=3
    banner "GUI-only rebuild (--gui-only)"
    step_gui_build
    step_symlinks
    step_desktop_entries
    printf '\n'
    ok "GUI rebuild and launcher refresh complete."
    exit 0
  elif [ "$MODE" != "install" ]; then
    run_hidden_mode
    exit $?
  fi
  main
fi
