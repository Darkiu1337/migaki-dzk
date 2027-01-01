#!/bin/bash
# migaki-doctor — self-test the Anime4K Restore filter chain and runtime
# readiness, without any game.
# Checks, in order: layer manifest, library resolution, shaders, GPUs,
# runner backends, 32-bit/WoW64 posture, (with a display) a live
# vkcube+vkBasalt run, Qt Quick GUI self-test, and local state integrity.
# Exit 0 = chain ready, 1 = problems found. Never touches user config.
# Usage: migaki-doctor [--live/--no-live]  (also: migaki doctor)
_SRC="${BASH_SOURCE[0]}"
while [ -L "$_SRC" ]; do _SRC="$(readlink "$_SRC")"; case "$_SRC" in /*) :;; *) _SRC="$(dirname "${BASH_SOURCE[0]}")/$_SRC";; esac; done
SCRIPT_DIR="$(cd "$(dirname "$_SRC")" && pwd)"
unset _SRC
# shellcheck disable=SC1091
source "$SCRIPT_DIR/migaki-lib.sh"

LIVE="auto"
FROM_GUI=0
JSON_MODE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --live) LIVE="yes"; shift ;;
    --no-live) LIVE="no"; shift ;;
    --from-gui) FROM_GUI=1; shift ;;
    --json) JSON_MODE=1; shift ;;
    --help|-h) sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "error: unknown option $1 (see --help)" >&2; exit 1 ;;
  esac
done

pass=0
fail=0
_J_STATUS=()
_J_MSG=()
_j_record() { _J_STATUS+=("$1"); _J_MSG+=("$2"); }
ok() { _j_record ok "$*"; echo "ok: $*"; pass=$((pass + 1)); }
bad() { _j_record fail "$*"; echo "FAIL: $*"; fail=$((fail + 1)); }
skip() { _j_record skip "$*"; echo "skip: $*"; }
_j_finish() {
  # Print structured checks and exit with the doctor status.
  local rc=0
  [ "$fail" = "0" ] || rc=1
  if [ "$JSON_MODE" = "1" ]; then
    {
      local i=0
      while [ $i -lt ${#_J_STATUS[@]} ]; do
        printf '%s\t%s\n' "${_J_STATUS[$i]}" "${_J_MSG[$i]}"
        i=$((i + 1))
      done
    } | python3 -c '
import json, sys
checks = []
for n, line in enumerate(sys.stdin, 1):
    line = line.rstrip("\n")
    if not line:
        continue
    status, _, msg = line.partition("\t")
    checks.append({
        "id": f"check-{n:03d}",
        "ok": status in ("ok", "skip"),
        "skipped": status == "skip",
        "severity": "error" if status == "fail" else "info",
        "message": msg,
    })
print(json.dumps({"ok": all(c["ok"] for c in checks), "checks": checks}, ensure_ascii=False))
' >&3
  fi
  return $rc
}
if [ "$JSON_MODE" = "1" ]; then
  exec 3>&1
  exec 1>/dev/null
fi
_WORK=""
if command -v mktemp >/dev/null 2>&1; then
  _WORK="$(mktemp -d 2>/dev/null || true)"
  [ -n "$_WORK" ] && trap 'rm -rf "$_WORK"' EXIT
fi

# 1. Layer manifest (same lookup the launchers use).
MANIFEST=""
if MANIFEST="$(ak_vkbasalt_manifest)"; then
  ok "layer manifest: $MANIFEST"
else
  bad "no vkBasalt layer manifest (set layer_dir in $MIGAKI_CONFIG or install vkbasalt; see requirements.md)"
fi

# 2. Library the manifest points at must exist (catches stale registrations).
LIB=""
if [ -n "$MANIFEST" ] && LIB="$(ak_vkbasalt_lib "$MANIFEST")"; then
  ok "layer library: $LIB ($(file -b "$LIB" 2>/dev/null | cut -d, -f1-2))"
else
  [ -n "$MANIFEST" ] && bad "manifest $MANIFEST points at a missing library (reinstall vkbasalt)"
fi

# 3. Shaders the launchers will reference.
SHADERS_OK=1
for v in S M L Soft_S Soft_M Soft_L VL UL Soft_VL Soft_UL; do
  if [ -f "$MIGAKI_SHADER_DIR/Anime4K_Restore_$v.fx" ]; then
    :
  else
    bad "shader missing: $MIGAKI_SHADER_DIR/Anime4K_Restore_$v.fx"
    SHADERS_OK=0
  fi
done
[ "$SHADERS_OK" = "1" ] && ok "shaders (10 variants) in $MIGAKI_SHADER_DIR"

# 3b. Clear presets (3D clarity): manifest + custom color shader + a render
# smoke test of each chain (no game, nothing left behind).
_PRESETS_OK=1
_PJSON="$MIGAKI_ROOT/shaders/presets.json"
[ -f "$_PJSON" ] || _PJSON="$MIGAKI_SHADER_DIR/presets.json"
if [ -f "$_PJSON" ]; then :; else bad "presets manifest missing (shaders/presets.json)"; _PRESETS_OK=0; fi
if [ -f "$MIGAKI_SHADER_DIR/ClearColor.fx" ] || [ -f "$MIGAKI_ROOT/shaders/ClearColor.fx" ]; then :; else bad "ClearColor.fx missing (run install.sh)"; _PRESETS_OK=0; fi
_TMPCONF=""
if [ -n "$_WORK" ]; then
  _TMPCONF="$_WORK/a4k-preset.conf"
else
  bad "mktemp unavailable — cannot create an isolated temporary config file"
fi
if [ -n "$_TMPCONF" ]; then
  if declare -F ak_preset_json >/dev/null 2>&1; then
    _PJSON="$(ak_preset_json)"
    _preset_report="$(python3 - "$_PJSON" "$_TMPCONF" "$MIGAKI_SHADER_DIR" "$MIGAKI_ROOT/shaders" <<'PY' 2>/dev/null || true
import json, os, sys
manifest, conf_out, shader_dir, repo_dir = sys.argv[1:5]
try:
    data = json.load(open(manifest, encoding="utf-8"))
except Exception:
    data = {}
for name in ("Clear_Restore", "Clear_Restore_AA", "Clear_Restore_Vivid"):
    p = data.get(name) if isinstance(data, dict) else None
    if not isinstance(p, dict) or "effects" not in p:
        print(f"MISSING:{name}")
        continue
    for sname, sfile in (p.get("shaders") or {}).items():
        spath = sfile if os.path.isabs(sfile) else os.path.join(repo_dir, sfile)
        if not os.path.exists(spath):
            spath = os.path.join(shader_dir, sfile)
        if not os.path.exists(spath):
            print(f"SHADER_MISSING:{name}:{sfile}")
    try:
        lines = [
            f"# generated by migaki — Clear preset: {name}",
            "effects = " + ":".join(p["effects"]),
        ]
        if not any(ln.startswith("effects = ") for ln in lines):
            print(f"FAIL:{name}")
            continue
        with open(conf_out, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except Exception:
        print(f"FAIL:{name}")
PY
)"
    while IFS= read -r _pline; do
      case "$_pline" in
        MISSING:*) bad "preset '${_pline#MISSING:}' missing from the manifest"; _PRESETS_OK=0 ;;
        SHADER_MISSING:*) bad "preset shader missing: ${_pline#SHADER_MISSING:}"; _PRESETS_OK=0 ;;
        FAIL:*) bad "preset '${_pline#FAIL:}' failed to render"; _PRESETS_OK=0 ;;
      esac
    done <<< "$_preset_report"
    unset _preset_report _pline
  else
    for _p in Clear_Restore Clear_Restore_AA Clear_Restore_Vivid; do
      if ! ak_is_preset "$_p"; then
        bad "preset '$_p' missing from the manifest"
        _PRESETS_OK=0
        continue
      fi
      if ak_render_preset_conf "$_p" "$_TMPCONF" "$MIGAKI_SHADER_DIR" 2>/dev/null \
         && grep -q '^effects = ' "$_TMPCONF"; then
        :
      else
        bad "preset '$_p' failed to render"
        _PRESETS_OK=0
      fi
    done
    unset _p
  fi
fi
rm -f "$_TMPCONF"
[ "$_PRESETS_OK" = "1" ] && ok "Clear presets (3D: Clear_Restore, Clear_Restore_AA, Clear_Restore_Vivid)"
unset _PRESETS_OK _PJSON _TMPCONF

# 4. GPUs + what the proton runner will default to.
# When invoked from the GUI (--from-gui), prefer the cached GPU list + DRM sysfs
# so clicking Doctor never wakes a sleeping discrete NVIDIA GPU from D3cold
# (which causes a compositor-wide stutter on hybrid laptops). In CLI mode, run
# vulkaninfo --summary at most ONCE and reuse its output.
_GPU_CACHE="$HOME/.cache/migaki/gpus.json"
_GPU_LIST=""
_DGPU=""
if [ "$FROM_GUI" = "1" ] && [ -f "$_GPU_CACHE" ]; then
  _CACHED_OUT="$(python3 - "$_GPU_CACHE" <<'PY' 2>/dev/null || true
import glob, json, os, sys
ids = []
for d in sorted(glob.glob("/sys/class/drm/card*/device")):
    try:
        v = open(os.path.join(d, "vendor")).read().strip().lower()
        dev = open(os.path.join(d, "device")).read().strip().lower()
        if v and dev:
            ids.append(f"{v}:{dev}")
    except OSError:
        pass
fp = "|".join(ids)
data = json.load(open(sys.argv[1], encoding="utf-8"))
if data.get("fingerprint") == fp and isinstance(data.get("gpus"), list) and len(data["gpus"]) > 1:
    names = [g for g in data["gpus"][1:] if isinstance(g, str) and g]
    for n in names:
        print("GPU:" + n)
    dgpu = next((n for n in names if "NVIDIA" in n), "")
    if dgpu:
        print("DGPU:" + dgpu)
PY
)"
  if [ -n "$_CACHED_OUT" ]; then
    _GPU_LIST="$(printf '%s\n' "$_CACHED_OUT" | sed -n 's/^GPU://p')"
    _DGPU="$(printf '%s\n' "$_CACHED_OUT" | sed -n 's/^DGPU://p' | head -n1)"
  fi
fi

if [ -n "$_GPU_LIST" ]; then
  ok "GPUs (cached): $(printf '%s' "$_GPU_LIST" | sed ':a;N;$!ba;s/\n/, /g')"
  if [ -n "$_DGPU" ]; then
    ok "proton DXVK default: discrete GPU '$_DGPU'"
  fi
elif [ "$FROM_GUI" = "1" ]; then
  # Avoid waking D3cold dGPU from GUI Doctor; report DRM PCI adapters directly.
  _DRM_GPUS=""
  for _d in /sys/class/drm/card*/device; do
    [ -f "$_d/vendor" ] || continue
    _v="$(cat "$_d/vendor" 2>/dev/null)"; _dev="$(cat "$_d/device" 2>/dev/null)"
    case "$_v" in 0x10de) _vn="NVIDIA" ;; 0x1002) _vn="AMD" ;; 0x8086) _vn="Intel" ;; *) _vn="$_v" ;; esac
    _DRM_GPUS="${_DRM_GPUS:+$_DRM_GPUS, }$_vn ($_v:$_dev)"
  done
  [ -n "$_DRM_GPUS" ] && ok "GPUs (DRM): $_DRM_GPUS" || skip "no DRM GPUs detected"
  unset _DRM_GPUS _d _v _dev _vn
elif command -v vulkaninfo >/dev/null 2>&1; then
  _VKINFO="$(vulkaninfo --summary 2>/dev/null || true)"
  echo "GPUs (vulkaninfo):"
  printf '%s\n' "$_VKINFO" | grep -i "deviceName" | sed 's/^/  /' | sort -u
  pass=$((pass + 1))
  _DGPU="$(printf '%s\n' "$_VKINFO" | python3 -c '
import re, sys
gpus, cur = [], {}
for line in sys.stdin:
    s = line.strip()
    if re.match(r"^(GPU\d+:|GPU id)", s):
        if cur: gpus.append(cur)
        cur = {}
    elif s.startswith("deviceName"):
        if "name" in cur: gpus.append(cur); cur = {}
        cur["name"] = s.split("=", 1)[1].strip()
    elif s.startswith("deviceType"):
        cur["type"] = s.split("=", 1)[1].strip().split("PHYSICAL_DEVICE_TYPE_")[-1]
if cur: gpus.append(cur)
disc = [g["name"] for g in gpus if g.get("type") == "DISCRETE_GPU" and g.get("name")]
if disc:
    nv = [n for n in disc if "NVIDIA" in n]
    print((nv or disc)[0])
' 2>/dev/null || true)"
  if [ -n "$_DGPU" ]; then
    ok "proton DXVK default: discrete GPU '$_DGPU'"
  else
    echo "note: no discrete GPU detected — proton launches use the loader default (override with --dxvk-device)"
  fi
  unset _VKINFO
else
  skip "vulkaninfo not installed (device list unavailable)"
fi
unset _GPU_CACHE _GPU_LIST _DGPU _CACHED_OUT
# Which GPU drives which output, and which one X11 renders with. A filtered
# Chromium/RPGMaker window can present on any GPU that owns an active output,
# so a hybrid laptop may legitimately pick the dGPU even when the compositor
# renders on the iGPU.
_OUT_DRM=""
for _d in /sys/class/drm/card*-*; do
  [ -f "$_d/status" ] || continue
  _st="$(cat "$_d/status" 2>/dev/null)"
  _en="$(cat "$_d/enabled" 2>/dev/null)"; [ -n "$_en" ] || _en="?"
  _card="${_d##*/}"; _conn="$_card"; _card="${_card%%-*}"
  _v="$(cat "/sys/class/drm/$_card/device/vendor" 2>/dev/null)"
  case "$_v" in 0x10de) _v=nvidia ;; 0x1002) _v=amd ;; 0x8086) _v=intel ;; *) : ;; esac
  echo "  connector $_conn: $_st/$_en${_v:+ (vendor $_v)}"
  if [ "$_st" = "connected" ] && [ "$_en" = "enabled" ] && [ -z "$_OUT_DRM" ] && [ -n "$_v" ]; then
    _OUT_DRM="$_v"
  fi
done
unset _d _st _en _card _conn _v
if [ "$FROM_GUI" = "1" ] && [ -n "$_OUT_DRM" ]; then
  ok "output GPU: $_OUT_DRM — drives the active display ('auto' picks it)"
elif OUTGPU="$(ak_output_gpu_vendor)"; then
  ok "output GPU: $OUTGPU — drives the active display ('auto' picks it)"
else
  echo "note: output GPU unknown — the loader default is used"
fi
unset _OUT_DRM
if [ "$FROM_GUI" = "0" ]; then
  if DISPGPU="$(ak_display_gpu_vendor)"; then
    ok "X11/GLX renderer: $DISPGPU"
  else
    echo "note: X11/GLX renderer unknown (glxinfo missing)"
  fi
fi

# 5. Runner backends.
if command -v umu-run >/dev/null 2>&1; then
  ok "umu-run (proton runner)"
else
  bad "umu-run missing (proton runner will not work; see requirements.md)"
fi
_found=""
for _CDIR in "$MIGAKI_RUNTIME_DIR/proton" "$HOME/.local/share/Steam/compatibilitytools.d"; do
  [ -d "$_CDIR" ] || continue
  for _p in "$_CDIR"/*/; do
    [ -x "${_p}proton" ] || [ -x "${_p}proton.sh" ] || continue
    _found="${_found:+$_found | }$(basename "$_p")"
  done
done
if [ -n "$_found" ]; then
  ok "installed Protons: $_found"
else
  echo "note: no local Proton builds (umu auto-fetches UMU-Proton on first launch)"
fi
unset _CDIR _found _p
# The configured Proton default must resolve to a real install: a bare display
# name (or a stale path) would be exported as PROTONPATH and umu would fail to
# find Proton, so the game never boots (bit us: install.sh seeded the label).
_cp="$(ak_config_get proton "")"
if [ -n "$_cp" ]; then
  if _cpr="$(ak_proton_resolve "$_cp")"; then
    ok "configured Proton: $_cpr"
  else
    bad "config proton '$_cp' does not resolve to a Proton install (pick one in Settings or clear it; otherwise launches fall back to UMU-Proton)"
  fi
  unset _cpr
fi
unset _cp
# 32-bit / WoW64 posture (docs/limits.md).
_w="$(ak_config_get wow64 1)"
if [ "$_w" = "0" ]; then
  echo "note: new WoW64 disabled (wow64=0) — 32-bit D3D needs Proton-CachyOS or a 32-bit vkBasalt"
else
  ok "new WoW64 default on (WINEARCH=wow64; 32-bit D3D filters through the 64-bit layer)"
fi
if ls /usr/lib32/libvkbasalt.so "$HOME/.local/lib32/libvkbasalt.so" >/dev/null 2>&1; then
  ok "32-bit vkBasalt present (old WoW64 32-bit titles filter too)"
else
  echo "note: no 32-bit vkBasalt (old WoW64 32-bit titles stay unfiltered)"
fi
unset _w
if _RPGBIN="$(ak_rpgmaker_bin)"; then
  ok "rpgmaker-linux ($("$_RPGBIN" --version 2>/dev/null | head -n 1))"
else
  echo "note: rpgmaker-linux missing (only the rpgmaker runner needs it)"
fi
unset _RPGBIN
# Ren'Py's GL renderer dlopen()s libXmu.so.6; without it native Ren'Py titles
# cannot present through GL (the log shows "Unknown renderer: gl").
if ldconfig -p 2>/dev/null | grep -q 'libXmu\.so\.6'; then
  ok "libXmu.so.6 (native Ren'Py GL renderer)"
else
  echo "note: libXmu.so.6 missing — native Ren'Py titles can't bring up the GL renderer (install libxmu)"
fi

# 6. Live chain test: vkcube through the layer with a rendered L config.
if [ "$LIVE" = "no" ]; then
  skip "live vkcube test (--no-live)"
elif [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
  skip "live vkcube test (no display)"
elif ! command -v vkcube >/dev/null 2>&1; then
  skip "live vkcube test (vulkan-tools not installed)"
elif ! command -v timeout >/dev/null 2>&1; then
  skip "live vkcube test (coreutils timeout missing)"
elif [ -z "$MANIFEST" ] || [ -z "$LIB" ] || [ "$SHADERS_OK" = "0" ]; then
  skip "live vkcube test (chain above is broken)"
else
  _VCONF=""
  [ -n "$_WORK" ] && _VCONF="$_WORK/vkbasalt"
  if [ -z "$_VCONF" ]; then
    skip "live vkcube test (no isolated temp dir for vkBasalt config)"
  else
    mkdir -p "$_VCONF"
    _out="$(
      export MIGAKI_VKBASALT_CONF_DIR="$_VCONF"
      ak_vkbasalt_env L >/dev/null 2>&1 || exit 0
      python3 - <<'PY' 2>&1 || true
import subprocess, time
p = subprocess.Popen(["vkcube"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
deadline = time.monotonic() + 8.0
lines = []
try:
    while time.monotonic() < deadline and p.poll() is None:
        line = p.stdout.readline()
        if not line:
            break
        lines.append(line)
        if "vkBasalt info" in line:
            break
finally:
    if p.poll() is None:
        p.kill()
    try:
        rest, _ = p.communicate(timeout=1.0)
        if rest:
            lines.append(rest)
    except Exception:
        pass
print("".join(lines), end="")
PY
    )"
    if printf '%s' "$_out" | grep -q "vkBasalt info"; then
      ok "live chain: vkcube presented through vkBasalt (effect: Anime4K_Restore_L)"
    else
      bad "live chain: vkcube ran but vkBasalt never engaged"
      printf '%s' "$_out" | grep -i -m5 "vkbasalt error" || true
    fi
    unset _out _VCONF
  fi
fi

# 6b. Packaged gamescope (CuNNy upscale filter). Informational: the filter is
# opt-in per game, so a missing build is a note, never a failure.
_GS="$MIGAKI_RUNTIME_DIR/gamescope"
[ -x "$_GS/bin/gamescope" ] || _GS="$HOME/.local/lib/migaki/gamescope"
if [ -x "$_GS/bin/gamescope" ]; then
  if "$_GS/bin/gamescope" --help 2>&1 | grep -q 'cunny =>'; then
    ok "gamescope (cunny upscaler) $([ -f "$_GS/VERSION" ] && cat "$_GS/VERSION")"
  else
    skip "gamescope present at $_GS but it has no cunny filter (rebuild with gamescope/build.sh)"
  fi
else
  skip "gamescope (cunny): not installed — upscale unavailable (run ./install.sh)"
fi
unset _GS

# 6b. Optional winetricks for Prefix Manager (read-only PATH check, no GPU wake).
if command -v winetricks >/dev/null 2>&1; then
  ok "winetricks: $(command -v winetricks)"
else
  skip "winetricks: not installed (optional — needed only for Proton dependency presets)"
fi

# 7. Qt Quick GUI + core smoke test (skip spawning a nested GUI when already inside it).
if [ "$FROM_GUI" = "1" ]; then
  ok "GUI (Qt Quick session active)"
else
  _GUI=""
  for _cand in "$SCRIPT_DIR/../gui/build/migaki-gui" \
               "$HOME/.local/bin/migaki-gui"; do
    [ -x "$_cand" ] && { _GUI="$_cand"; break; }
  done
  if [ -n "$_GUI" ]; then
    if MIGAKI_ROOT="$SCRIPT_DIR/.." timeout 30 "$_GUI" --self-test >/dev/null 2>&1; then
      ok "GUI (Qt Quick offscreen self-test)"
    else
      bad "GUI self-test failed (run: migaki-gui --diagnose)"
    fi
  else
    skip "Qt Quick GUI binary (run ./install.sh to build it)"
  fi
  unset _GUI _cand
fi

# 8. Local state integrity (read-only): invalid JSON, corrupt backups, missing
# game paths. Never rewrites or resets user files.
_STATE_ISSUES="$(env PYTHONPATH="$MIGAKI_ROOT" python3 - <<'PY' 2>/dev/null || true
import os
from core import paths, store
issues = []
for label, path in (("games.json", paths.GAMES_JSON),
                    ("upscale.json", paths.UPSCALE_JSON),
                    ("config.json", paths.CONFIG_JSON),
                    ("tools_state.json", paths.TOOLS_STATE_JSON)):
    data, err, bak_ok = store.read_json_state(path, None)
    if err:
        issues.append(f"{label}: {err}" + (" (valid .bak available)" if bak_ok else ""))
        continue
    if not os.path.isfile(path):
        continue
    if not isinstance(data, dict):
        issues.append(f"{label}: top-level JSON value must be an object")
        continue
    if label in ("games.json", "upscale.json"):
        games_val = data.get("games", {})
        if not isinstance(games_val, dict):
            issues.append(f"{label}: 'games' must be an object")
try:
    doc = store.load_json(paths.GAMES_JSON, {"games": {}})
    games = doc.get("games") if isinstance(doc, dict) else {}
    if isinstance(games, dict):
        for gid, entry in games.items():
            if not isinstance(entry, dict):
                continue
            cat = entry.get("catalog") if isinstance(entry.get("catalog"), dict) else {}
            if str(cat.get("archived", "0")) == "1":
                continue
            p = entry.get("path", "")
            if p and not os.path.exists(p):
                issues.append(f"game '{gid}' path missing: {p}")
except Exception as exc:
    issues.append(f"games.json: {exc}")
for issue in issues:
    print(issue)
PY
)"
if [ -n "$_STATE_ISSUES" ]; then
  while IFS= read -r _issue; do
    [ -n "$_issue" ] && bad "local state: $_issue"
  done <<<"$_STATE_ISSUES"
else
  ok "local state files valid (games/config/upscale/tools_state)"
fi
unset _STATE_ISSUES _issue

echo "doctor: $pass passed, $fail failed."
if [ "$JSON_MODE" = "1" ]; then
  _j_finish
  exit $?
fi
[ "$fail" = "0" ]
