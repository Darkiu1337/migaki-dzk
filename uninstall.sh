#!/bin/bash
# uninstall.sh — remove what install.sh deployed. Never touches your game
# library (~/.config/migaki/games.json) or config.json.
# Usage: ./uninstall.sh [--dry-run] [--remove-runtime]
#   --dry-run        list what would be removed/kept without changing anything
#   --remove-runtime also remove runtime/{gamescope,proton,rpgmaker-linux,textractor}
#                    (never prefixes/ or backups/); without it runtime is kept
set -e
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DRY_RUN=0
REMOVE_RUNTIME=0
while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --remove-runtime) REMOVE_RUNTIME=1; shift ;;
    --help|-h) sed -n '2,/^$/p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "error: unknown option $1 (see --help)" >&2; exit 1 ;;
  esac
done
SHADER_DST="$HOME/.local/share/gamescope/reshade/Shaders"
if [ "$DRY_RUN" = "1" ]; then
  echo "dry-run: no files will be removed."
  for f in "$HOME/.local/bin/migaki" "$HOME/.local/bin/migaki-gui" \
           "$HOME/.local/bin/anime4k" "$HOME/.local/bin/anime4k-gui" \
           "$HOME/.local/bin/vn-launch" "$HOME/.local/bin/vn-textbox" \
           "$HOME/.local/bin/vn-translate" "$HOME/.local/bin/vn-textbox-qml" \
           "$HOME/.local/bin/rpgmaker-linux"; do
    [ -e "$f" ] || [ -L "$f" ] && echo "would remove: $f"
  done
  for v in S M L Soft_S Soft_M Soft_L VL UL Soft_VL Soft_UL; do
    dst="$SHADER_DST/Anime4K_Restore_$v.fx"
    src="$ROOT/shaders/Anime4K_Restore_$v.fx"
    if [ -f "$dst" ]; then
      if [ -f "$src" ] && cmp -s "$dst" "$src"; then
        echo "would remove shader: $dst"
      else
        echo "would keep modified shader: $dst"
      fi
    fi
  done
  for f in ClearColor.fx presets.json; do
    dst="$SHADER_DST/$f"
    src="$ROOT/shaders/$f"
    if [ -f "$dst" ]; then
      if [ -f "$src" ] && cmp -s "$dst" "$src"; then
        echo "would remove shader: $dst"
      else
        echo "would keep modified shader: $dst"
      fi
    fi
  done
  [ -e "$HOME/.local/bin/dlx" ] && echo "would remove stale: $HOME/.local/bin/dlx"
  for desk in migaki.desktop migaki-gui.desktop anime4k.desktop anime4k-gui.desktop; do
    [ -f "$HOME/.local/share/applications/$desk" ] && \
      echo "would remove desktop entry: $desk"
  done
  for s in 16 24 32 48 64 128 256; do
    for n in migaki anime4k; do
      f="$HOME/.local/share/icons/hicolor/${s}x${s}/apps/$n.png"
      [ -f "$f" ] && echo "would remove icon: $f"
    done
  done
  for f in "$HOME/.local/share/icons/hicolor/scalable/apps/migaki.svg" \
           "$HOME/.local/share/icons/hicolor/scalable/apps/anime4k.svg" \
           "$HOME/.local/share/pixmaps/migaki.png" \
           "$HOME/.local/share/pixmaps/anime4k.png"; do
    [ ! -L "$f" ] && [ -f "$f" ] && echo "would remove icon: $f"
  done
  for _ext_uuid in vn-textbox-top@migaki vn-textbox-top@anime4k; do
    _ak_ext="$HOME/.local/share/gnome-shell/extensions/$_ext_uuid"
    [ -d "$_ak_ext" ] && echo "would remove GNOME Shell extension: $_ak_ext"
  done
  if ls "$HOME/.config/migaki"/vkbasalt-*.conf "$HOME/.config/anime4k"/vkbasalt-*.conf \
        >/dev/null 2>&1; then
    echo "would remove vkBasalt preset configs"
  fi
  if [ -f "$HOME/.local/share/vkBasalt/.migaki-installed" ] || \
     [ -f "$HOME/.local/share/vkBasalt/.anime4k-installed" ]; then
    echo "would remove source-built vkBasalt"
  fi
  for c in "$ROOT/runtime/gamescope" "$ROOT/runtime/proton" "$ROOT/runtime/rpgmaker-linux" \
           "$ROOT/runtime/textractor" "$HOME/.local/lib/migaki/gamescope"; do
    [ -e "$c" ] || continue
    if [ "$REMOVE_RUNTIME" = "1" ]; then
      echo "would remove runtime component: $c"
    else
      echo "would keep runtime component (use --remove-runtime): $c"
    fi
  done
  for cache in "$HOME/.cache/migaki" "$HOME/.cache/anime4k" "$HOME/.cache/vn-translate"; do
    [ -d "$cache" ] && echo "would remove cache: $cache"
  done
  for keep in "$HOME/.config/migaki/games.json" "$HOME/.config/migaki/config.json" \
              "$HOME/.config/migaki/upscale.json" "$HOME/.config/migaki/glossary" \
              "$ROOT/runtime/backups" "$ROOT/runtime/prefixes"; do
    [ -e "$keep" ] && echo "would keep (user data): $keep"
  done
  echo "dry-run complete."
  exit 0
fi
removed=0
kept=0
for v in S M L Soft_S Soft_M Soft_L VL UL Soft_VL Soft_UL; do
  dst="$SHADER_DST/Anime4K_Restore_$v.fx"
  src="$ROOT/shaders/Anime4K_Restore_$v.fx"
  if [ -f "$dst" ]; then
    if [ -f "$src" ] && cmp -s "$dst" "$src"; then
      rm -f "$dst"
      removed=1
    else
      echo "kept $dst (differs from this repo copy; remove by hand if unwanted)"
      kept=1
    fi
  fi
done
for f in ClearColor.fx presets.json; do
  dst="$SHADER_DST/$f"
  src="$ROOT/shaders/$f"
  if [ -f "$dst" ]; then
    if [ -f "$src" ] && cmp -s "$dst" "$src"; then
      rm -f "$dst"
      removed=1
    else
      echo "kept $dst (differs from this repo copy; remove by hand if unwanted)"
      kept=1
    fi
  fi
done
[ "$removed" = "1" ] && echo "removed deployed shaders."
[ "$kept" = "1" ] && echo "(some shader files were kept, see above.)"
for link in "$HOME/.local/bin/migaki" "$HOME/.local/bin/migaki-gui" \
            "$HOME/.local/bin/anime4k" "$HOME/.local/bin/anime4k-gui" \
            "$HOME/.local/bin/vn-launch" "$HOME/.local/bin/vn-textbox" \
            "$HOME/.local/bin/vn-translate" "$HOME/.local/bin/vn-textbox-qml" \
            "$HOME/.local/bin/rpgmaker-linux"; do
  if [ -L "$link" ]; then
    rm -f "$link"
    echo "removed symlink $link"
  fi
done
# install.sh writes ~/.local/bin/migaki-gui as a wrapper script, not a symlink.
if [ -f "$HOME/.local/bin/migaki-gui" ] \
   && head -n2 "$HOME/.local/bin/migaki-gui" 2>/dev/null | grep -q "Generated by migaki's install.sh"; then
  rm -f "$HOME/.local/bin/migaki-gui"
  echo "removed wrapper ~/.local/bin/migaki-gui"
fi
# Stale DLX binary from older installs (DLX support was removed).
if [ -e "$HOME/.local/bin/dlx" ]; then
  rm -f "$HOME/.local/bin/dlx"
  echo "removed stale ~/.local/bin/dlx"
fi
for desk in migaki.desktop migaki-gui.desktop anime4k.desktop anime4k-gui.desktop; do
  if [ -f "$HOME/.local/share/applications/$desk" ]; then
    rm -f "$HOME/.local/share/applications/$desk"
    echo "removed desktop entry $desk"
  fi
done
# App icon deployed by install.sh --desktop (hicolor set + pixmaps fallback).
_icon_removed=0
for s in 16 24 32 48 64 128 256; do
  for n in migaki anime4k; do
    f="$HOME/.local/share/icons/hicolor/${s}x${s}/apps/$n.png"
    [ -f "$f" ] && { rm -f "$f"; _icon_removed=1; }
  done
done
for f in "$HOME/.local/share/icons/hicolor/scalable/apps/migaki.svg" \
         "$HOME/.local/share/icons/hicolor/scalable/apps/anime4k.svg" \
         "$HOME/.local/share/pixmaps/migaki.png" \
         "$HOME/.local/share/pixmaps/anime4k.png"; do
  [ ! -L "$f" ] && [ -f "$f" ] && { rm -f "$f"; _icon_removed=1; }
done
if [ "$_icon_removed" = "1" ]; then
  command -v gtk-update-icon-cache >/dev/null 2>&1 && \
    gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1 || true
  command -v update-desktop-database >/dev/null 2>&1 && \
    update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
  echo "removed deployed app icon"
fi
# GNOME Shell extension for the textbox Top, if install.sh deployed it
# (both the current uuid and the pre-rename one).
for _ext_uuid in vn-textbox-top@migaki vn-textbox-top@anime4k; do
  _ak_ext="$HOME/.local/share/gnome-shell/extensions/$_ext_uuid"
  if [ -d "$_ak_ext" ]; then
    if command -v gnome-extensions >/dev/null 2>&1; then
      gnome-extensions disable "$_ext_uuid" 2>/dev/null || true
    fi
    rm -rf "$_ak_ext"
    echo "removed GNOME Shell extension $_ext_uuid"
  fi
done
rm -f "$HOME/.config/migaki"/vkbasalt-*.conf "$HOME/.config/anime4k"/vkbasalt-*.conf
if [ -f "$HOME/.local/share/vkBasalt/.migaki-installed" ] \
   || [ -f "$HOME/.local/share/vkBasalt/.anime4k-installed" ]; then
  rm -f "$HOME/.local/share/vkBasalt/.migaki-installed" \
        "$HOME/.local/share/vkBasalt/.anime4k-installed"
  rm -f "$HOME/.local/lib/libvkbasalt.so" "$HOME/.local/lib64/libvkbasalt.so"
  rm -f "$HOME/.local/share/vulkan/implicit_layer.d/vkBasalt.json"
  rmdir "$HOME/.local/share/vkBasalt" 2>/dev/null || true
  echo "removed source-built vkBasalt (system packages it pulled in are left alone)."
fi
# Runtime components installed by install.sh live under <repo>/runtime/ (plus
# the legacy gamescope fork path). Remove the binaries/runtimes but always
# preserve prefixes/ and backups/ (user data).
if [ "$REMOVE_RUNTIME" = "1" ]; then
  for _comp in "$ROOT/runtime/gamescope" "$ROOT/runtime/proton" \
               "$ROOT/runtime/rpgmaker-linux" "$ROOT/runtime/textractor" \
               "$HOME/.local/lib/migaki/gamescope"; do
    if [ -e "$_comp" ]; then
      rm -rf "$_comp"
      echo "removed runtime component $_comp"
    fi
  done
  unset _comp
else
  echo "kept runtime components (pass --remove-runtime to remove gamescope/proton/rpgmaker-linux/textractor)"
fi
# Regenerable caches/logs (icon extraction, GUI/translate logs, isolated
# DeepL browser profile). Your library and config are never touched.
for cache in "$HOME/.cache/migaki" "$HOME/.cache/anime4k" "$HOME/.cache/vn-translate"; do
  if [ -d "$cache" ]; then
    rm -rf "$cache"
    echo "removed cache $cache"
  fi
done
echo "done. Kept (your data): ~/.config/migaki/{games,config,upscale}.json, glossary, runtime/prefixes and runtime/backups."
echo "System packages are never removed. Delete the repo directory itself to finish: $ROOT"
