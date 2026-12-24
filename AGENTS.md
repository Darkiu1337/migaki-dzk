# AGENTS.md — Migaki Linux

Guide for AI coding agents working on `migaki-dzk`.

## 1. What Migaki Is

**Migaki** (`migaki-dzk`) is a Linux desktop launcher and graphics/translation pipeline for visual novels, RPG Maker MV/MZ, Ren'Py, native Linux games, and Windows games (via Proton / `umu-run`). It combines:

- **1:1 Restoration & 3D Post-Processing Shaders** — Anime4K v4.0 Restore CNN (`S/M/L/VL/UL` + `Soft_*`) and 3D Clear presets (`Clear`, `Clear_Vivid`, `Clear_AA`) applied through `vkBasalt` or `gamescope --reshade-effect`.
- **2x Neural Upscaling** — Custom patched `gamescope` build with CuNNy NVL compute filters (`4x12`, `4x16`, `4x24`, `8x32`) plus `fsr` / `nis` / `pixel` / `linear`.
- **Live Translation Pipeline** — Text hooking (Textractor, TyranoScript, RPG Maker MV/MZ), WebSocket bridge, translator backends (including DeepL CDP), and an overlay textbox (`translate/`).
- **Per-Engine Runner Tools** — Non-destructive RPG Maker MV/MZ and Ren'Py patches/tweaks (with automatic backups and reversible state).
- **Native Qt 6 Quick GUI** — Omarchy-styled desktop app (`gui/`) with live system theme tracking, `en` / `pt-BR` / `pt` translations, A/B unfiltered launch mode, live logs, and built-in environment doctor.

---

## 2. Repository Map

```text
migaki-dzk/
├── gui/                    # C++17 + Qt 6 Quick (QML) desktop app
│   ├── CMakeLists.txt
│   ├── bin/build           # Release CMake build -> gui/build/migaki-gui
│   ├── bin/test            # Build + offscreen ctest runner
│   ├── src/
│   │   ├── main.cpp        # Entrypoint, QML engine, theme/i18n/portal setup
│   │   ├── backend.{h,cpp} # Library state, async QProcess orchestration, tools, doctor
│   │   ├── theme.{h,cpp}   # Live Omarchy colors.toml watcher + fallback palette
│   │   ├── translator.{h,cpp} # JSON i18n loader (gui/src/i18n/*.json)
│   │   ├── portalfilepicker.{h,cpp} # xdg-desktop-portal native file/folder picker
│   │   ├── Main.qml, VariantCard.qml, RunnerToolsPane.qml, Dialogs.qml, AppButton.qml, AppSwitch.qml
│   │   └── i18n/{en,pt-BR,pt}.json
│   └── tests/migaki_tests.cpp # Qt Test suite (runs offscreen)
│
├── core/                   # Shared Python backend (CLI JSON API + helpers)
│   ├── __main__.py         # Subcommand dispatcher (`python3 -m core <cmd>`)
│   ├── paths.py            # Single source of truth for repo/runtime/XDG paths & VARIANT_CATALOG
│   ├── store.py            # games.json & config.json persistence
│   ├── library.py          # Entry validation & reconciliation
│   ├── detect.py           # Auto-detect runner, engine, executable, RPG Maker / Ren'Py layout
│   ├── commands.py         # Build launch argv/env for Proton, RPG Maker, Native, Gamescope, Translate
│   ├── system.py           # Sysfs GPU/PCI probing (no GPU wake), Proton discovery, presets, locales
│   ├── upscale.py          # Per-game upscale.json profiles, CuNNy filter catalog & recommendations
│   ├── process.py          # Live process / stray cleanup / session stopping
│   ├── icons.py            # Game icon extraction & caching
│   ├── tools_rpgmaker.py   # RPG Maker MV/MZ tweaks & package.json repair (reversible backups)
│   └── tools_renpy.py      # Ren'Py tweaks (dev console, rollback, text speed, etc.)
│
├── scripts/                # Bash runners and CLI entrypoints
│   ├── migaki              # Main launcher (GUI by default; CLI/TUI subcommands)
│   ├── migaki-lib.sh       # Shared shell library (paths, locale, Proton/WoW64, vkBasalt, gamescope)
│   ├── proton-migaki.sh    # Windows/Proton runner (umu-run, DXVK, WoW64, vkBasalt)
│   ├── rpgmaker-migaki.sh  # RPG Maker MV/MZ runner (rpgmaker-linux/NW.js, Zink, gamescope F4 helper)
│   ├── native-migaki.sh    # Native 64-bit Linux runner (Vulkan direct or OpenGL via Zink)
│   ├── gamescope-migaki.sh # Wraps inner runner in patched gamescope (-F cunny, -r Hz, --prefer-vk-device)
│   └── migaki-doctor.sh    # Environment diagnostics (supports `--from-gui --no-live`)
│
├── shaders/                # ReShade FX shaders & vkBasalt presets
│   ├── Anime4K_Restore_*.fx # 10 variants (S/M/L/VL/UL + Soft_*) ported from Magpie HLSL
│   ├── gen_restore_fx.py   # Generator: Magpie HLSL -> portable single-RT ReShade FX
│   ├── ClearColor.fx       # 3D color/vibrance shader
│   ├── presets.json        # Clear / Clear_Vivid / Clear_AA preset definitions
│   └── vkbasalt.conf.in    # vkBasalt config template
│
├── gamescope/              # Custom gamescope build + CuNNy shaders + patches
│   ├── base.txt            # Pinned upstream ValveSoftware/gamescope commit & wlroots commit
│   ├── build.sh            # Clones pinned base into auto-cleaned tmp dir, applies patches, installs
│   ├── shaders/CuNNy/      # 4x12, 4x16, 4x24, 8x32 NVL compute shaders + gen_cunny.py
│   └── patches/
│       ├── 0001-wlroots-libinput-keypad-slide.patch
│       ├── 0002-cunny-nvl-models.patch
│       ├── 0003-sdl-clean-shutdown.patch
│       └── 0004-clean-shutdown-vblank.patch
│
├── translate/              # Live VN/RPG Maker translation overlay & hookers
│   ├── vn-launch.sh, ws_bridge.py, vn_translate.py, hook_client.py, deepl_cdp.py
│   ├── textbox.py, qml/Textbox.qml, placement.py, clean.py, names.py, cfg.py
│   ├── rpgmaker_bridge.py, rpgmaker_hook.js, tyrano_hook.py
│   └── bridge-fixed/       # Patched Textractor WebSocket DLLs (x86/x64)
│
├── tests/                  # Python unit tests (`test_core.py`, `test_tools.py`)
├── docs/                   # `limits.md`, `translate.md`, README media
├── install.sh / uninstall.sh # Dependency checker, gamescope/GUI/desktop installer (`--check-only`)
└── runtime/                # UNTRACKED (gitignored) local runtime artifacts (see below)
```

---

## 3. Runtime, Config, and Cache Layout

All local runtime binaries and mutable prefixes are consolidated under `<repo>/runtime/` (gitignored — **never commit files inside `runtime/`**):

- `runtime/gamescope/bin/{gamescope,gamescopereaper}` — Patched gamescope install (`gamescope/build.sh --prefix runtime/gamescope`).
- `runtime/proton/` — Locally installed Proton/GE-Proton builds (in addition to Steam's `compatibilitytools.d`).
- `runtime/rpgmaker-linux/` — Local `rpgmaker-linux` runtime.
- `runtime/textractor/` — Textractor installation for Windows VN hooking.
- `runtime/prefixes/` — Wine/Proton prefixes (`runtime/prefixes/default` for shared mode, per-game dirs for isolated mode).
- `runtime/backups/` — Pre-modification backups created by `core/tools_rpgmaker.py` and `core/tools_renpy.py`.

User configuration & cache follow XDG paths (`core/paths.py`):

- `~/.config/migaki/games.json` — Library entries (override with `MIGAKI_GAMES_JSON` in tests).
- `~/.config/migaki/config.json` — Global settings (`proton`, `prefix`, `shader_dir`, `wow64`, `layer_dir`, etc.).
- `~/.config/migaki/upscale.json` — Per-game upscale filter, observed resolution, and recommendations.
- `~/.config/migaki/tools_state.json` — Applied runner tool state.
- `~/.cache/migaki/{icons,gpus.json,upscale,urm,downloads}` — Caches and logs.

---

## 4. Architecture & Execution Flow

### GUI ↔ Core ↔ Runners

1. **GUI (`gui/src/backend.cpp`)** owns the reactive QML state and invokes `python3 -m core <subcommand>` asynchronously via `QProcess` for detection, command building, tool toggling, GPU/Proton discovery, and live thread polling. It reads/writes JSON config cleanly and launches games via `QProcess` using the argv returned by `python3 -m core command`.
2. **Core (`core/`)** is the single source of truth for:
   - Library schema (`core/store.py`, `core/library.py`)
   - Game/engine auto-detection (`core/detect.py`)
   - Exact command-line construction (`core/commands.py`)
   - Shader & upscale catalogs (`core/paths.py`, `core/system.py`, `core/upscale.py`)
   - Runner tools (`core/tools_rpgmaker.py`, `core/tools_renpy.py`)
3. **Launch Pipeline (`scripts/`)**:
   - **Normal launch (no upscale)**: `proton-migaki.sh` / `rpgmaker-migaki.sh` / `native-migaki.sh` sets up locale, GPU/DXVK/Zink, and `vkBasalt` (unless `shaders` is off or A/B unfiltered mode is requested).
   - **2x Upscale enabled**: `core/commands.py` wraps the inner runner in `scripts/gamescope-migaki.sh`, passing `--prefer-vk-device <vendor:device>`, `-r <display_hz>`, `-w/-h` (game render size), `-W/-H` (output size), `-F <cunny|fsr|nis|...>`, and `--reshade-effect` when shaders are also enabled (avoiding double-filtering with `vkBasalt`).
   - **Live Translation enabled**: `core/commands.py` builds a `translate/vn-launch.sh` command (or RPG Maker / Tyrano bridge) that spawns the hooker, `ws_bridge.py`, `vn_translate.py`, and `textbox.py`.

---

## 5. Build, Test, and Check Commands

Run these before committing or pushing changes:

```bash
# 1. Build Qt Quick GUI + run C++/QML offscreen test suite
./gui/bin/test -V

# 2. Run Python core & runner tools unit tests
python3 -m unittest discover -s tests -v

# 3. Verify environment doctor (GUI-safe mode, no GPU-waking probes)
./scripts/migaki-doctor.sh --from-gui --no-live

# 4. Verify installer dependency & layout check (read-only)
./install.sh --check-only

# 5. Rebuild patched gamescope (only needed when editing gamescope/ patches or shaders)
./gamescope/build.sh --prefix runtime/gamescope
```

To build only the GUI binary without running tests:

```bash
./gui/bin/build
```

---

## 6. Critical Invariants & Known Pitfalls

Follow these rules carefully — each corresponds to a real bug previously fixed in this repo:

1. **Never wake runtime-suspended GPUs in GUI / refresh / doctor paths.**
   - `core/system.py` resolves GPU PCI IDs via DRM sysfs (`/sys/class/drm/card*/device/{vendor,device,boot_vga}`), which never wakes a suspended dGPU.
   - Do **not** invoke `vulkaninfo` or `glxinfo` synchronously from GUI refreshes or `migaki-doctor.sh --from-gui` — waking a hybrid laptop's dGPU stalls the UI/compositor.
2. **Keep `Shaders` and `2x Upscale` independent.**
   - In both `core/commands.py` and `gui/src/Main.qml`, shaders (`shaders` + `variant`) and 2x upscale (`upscale` + `upscale.json` filter) are separate toggles. Turning off shaders must still allow upscale-only runs, and turning off upscale must still allow shader-only runs.
3. **Default FPS cap is `off`.**
   - New game entries must default `fps` to `"off"` (not `"60"`). Let gamescope auto-pass `-r <display_hz>` from the active monitor rather than capping at 60 Hz on high-refresh displays.
4. **Hybrid GPU selection for gamescope (`--prefer-vk-device`).**
   - When `gpu` is `"auto..."`, `core/system.py` must prefer the discrete GPU (`boot_vga == 0`, e.g., NVIDIA `10de:xxxx`) over the integrated GPU so gamescope doesn't accidentally render/upscale on the iGPU.
5. **RPG Maker MV/MZ inside gamescope needs DOM fullscreen.**
   - NW.js inside gamescope can clip 1px (`1023x767` instead of `1024x768`) until fullscreen is triggered, causing subtle blur. `scripts/rpgmaker-migaki.sh` injects a temporary autoload calling `Graphics._requestFullScreen()` when running inside gamescope — preserve this behavior and ensure it cleans up after itself.
6. **Gamescope clean shutdown patches (`0003` & `0004`).**
   - Upstream gamescope SDL backend has two shutdown crashes: `SIGABRT` from an unjoined `CSDLBackend::m_SDLThread` (`0003-sdl-clean-shutdown.patch`) and `SIGSEGV` in `present_wait_thread_func()` -> `CVBlankTimer::CalcNextWakeupTime()` after `IBackend::Set(nullptr)` (`0004-clean-shutdown-vblank.patch`).
   - Any time you modify `gamescope/patches/`, rebuild and stress-test shutdown with live rendering (e.g., `glxgears` inside `runtime/gamescope/bin/gamescope --backend sdl ...`) and verify exit code `0` and **zero** new `coredumpctl` entries.
7. **GUI thread discipline & i18n parity.**
   - Never run blocking subprocesses on the Qt GUI thread (`gui/src/backend.cpp`); use async `QProcess` helpers.
   - Whenever adding or renaming user-facing QML strings, update all three locale files: `gui/src/i18n/en.json`, `gui/src/i18n/pt-BR.json`, and `gui/src/i18n/pt.json`.
   - Keep QML/C++ tests runnable headless via `QT_QPA_PLATFORM=offscreen`.
8. **Locale safety (`HOST_LC_ALL`).**
   - `scripts/migaki-lib.sh` only exports `HOST_LC_ALL` if the requested locale is actually generated on the host (`locale -a`). Forcing an ungenerated locale breaks Emote/.NET engines under pressure-vessel (see `docs/limits.md`).
9. **Test isolation.**
   - Never let tests read or modify `~/.config/migaki/`. Always pass temporary directories (`MIGAKI_GAMES_JSON`, temporary `configDir` in `Backend`, etc.).
10. **Shader generation (`shaders/gen_restore_fx.py`).**
    - The 10 committed `shaders/Anime4K_Restore_*.fx` files are self-contained and require no external checkout at runtime. They expand rectangular matrix math to `dot()` and split multi-RT passes to single-RT passes for maximum compatibility across `vkBasalt` and `gamescope --reshade-effect`.
