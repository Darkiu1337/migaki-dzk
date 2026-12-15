<div align="center">
  <img src="gui/src/migaki.svg" width="76" alt="Migaki" />
  <h1>Migaki (磨き)</h1>
  <p><strong>Native Linux launcher, shader/upscale pipeline, engine toolkit, and live translator for Visual Novels, RPG Maker, Ren'Py, and Windows/Linux games.</strong></p>
  <p>
    <strong>English</strong> &nbsp;·&nbsp; <a href="README.pt-BR.md">Português (Brasil)</a>
  </p>
  <p>
    <a href="#install"><img src="https://img.shields.io/badge/platform-Linux-1f6feb?style=flat-square" alt="Linux" /></a>
    <img src="https://img.shields.io/badge/GUI-Qt%206%20Quick-41cd52?style=flat-square" alt="Qt 6 Quick" />
    <img src="https://img.shields.io/badge/graphics-Vulkan%20%7C%20DXVK%20%7C%20Zink-e34c26?style=flat-square" alt="Vulkan" />
    <img src="https://img.shields.io/badge/languages-EN%20%7C%20pt--BR-8957e5?style=flat-square" alt="EN | pt-BR" />
  </p>
</div>

---

## Visual Preview

*Anime4K Restore L at 1080p — cleaner line art, calmer gradients, and reduced compression artifacts without changing resolution.*

| Game | Off | **Restore L** |
|---|---|---|
| Daily Lives of My Countryside *(RPG Maker)* | ![off](docs/assets/daily-off.png) | ![filtered](docs/assets/daily-filtered.png) |
| Useless Princess & the Village Renovation *(RPG Maker)* | ![off](docs/assets/princess-off.png) | ![filtered](docs/assets/princess-filtered.png) |
| Ochiru Hitozuma *(KiriKiri / Proton)* | ![off](docs/assets/ochiru-off.png) | ![filtered](docs/assets/ochiru-filtered.png) |

[![Usage demo — filtered gameplay (Restore L)](docs/assets/usage-poster.jpg)](docs/assets/usage.mp4)

---

## Key Features

### Shaders, Upscale & Frame Pacing
- **Independent Shader & Upscale toggles** organized into clean family dropdowns:
  - **Shaders**: **Anime4K Restore** (`S / M / L / VL / UL`), **Anime4K Restore Soft** (`Soft_S`–`Soft_UL` for aliased/downscaled art), and **3D** (`Clear`, `Clear_Vivid`, `Clear_AA`).
  - **Upscale**: **CuNNy** (`4x12`, `4x16`, `4x24`, `8x32` NVL), **Anime4K** (`CNN UL`), **Spatial** (`AMD FSR 1.0`, `NVIDIA Image Scaling`), and **Classic** (`Pixel`, `Bilinear`, `Nearest`), with per-game resolution profiling.
- **A/B Comparison** — launch any game completely unfiltered in one click (`U`).
- **Flexible FPS Control** — `Off`, `VSync`, quick presets (`30 / 60 / 90 / 120 / 144`), or `Custom` numeric cap, centered in its own card; the optional **MangoHud** overlay lives under Runner Tools.

### Smart Runners & Multi-Target Detection
- **Three runners**: **Proton** (`umu-run`, DXVK/VKD3D, Wine new WoW64 for 32-bit titles, shared or per-game prefixes, per-game locale), **RPG Maker MV/MZ** (`rpgmaker-linux`), and **Native Linux** (Vulkan direct or OpenGL via Zink).
- **Automatic engine detection & Launch Target picker**: resolves `.sh` launchers, RPG Maker folders, and Windows `.exe`s — and detects multi-executable or patched titles (such as `Game_en.exe` alongside `Game.exe`), letting you switch targets in one click while keeping all engine tools available.
- **Hybrid GPU aware**: prefers the discrete GPU automatically via sysfs without waking suspended GPUs in the UI.
- **Shared RPG Maker NW.js runtime**: every game runs from the wrapper's single `package.json` manifest (patched per launch), so games only need a root `package.json` to exist for engine sniffing — Migaki creates a minimal one automatically when a repack lacks it.

### Built-in Engine Tools *(reversible, with automatic backups)*
- **MangoHud Overlay *(any runner)*** — one switch in Runner Tools plus quick presets, per-metric toggles (FPS, frametime graph, GPU/CPU, RAM/VRAM, temps, power), position, font size, background opacity, and raw `MANGOHUD_CONFIG` passthrough.
- **RPG Maker MV / MZ**:
  - **Live Editor & Trainer** — real-time WebSocket editor in the GUI plus an in-game **`F7`** overlay (battle win/flee/invincibility, party HP/MP/TP/stats, gold/items/weapons/armors, switches & variables, teleport/noclip/speed, save/debug tools).
  - **Asset Decrypter** — decrypts encrypted images and audio by folder while preserving the original directory structure (with automatic key detection and PNG header key recovery).
  - **QoL Plugins** — Hide Textbox (`H`), Stop `Alt` Dialogue Skip, and 100 Manual Save Slots.
- **Ren'Py *(Linux & Proton)***:
  - **UnRenPy** — native Linux `.rpa` archive extractor, bundled `unrpyc` `.rpyc` decompiler, and console/dev/rollback/skip tweaks.
  - **Universal Ren'Py Mod (URM)**, **Live Textbox Editor** (`Shift+T` / `F8`), and per-game `RENPY_RENDERER` selector.

### Live VN Translation
- Automatic text hooking (**Textractor** x86/x64, **Tyrano/Electron CDP**, and **RPG Maker** JS bridge) paired with DeepL translation, name glossary, context memory, and a floating overlay textbox. See [docs/translate.md](docs/translate.md).

### Native Qt 6 Quick Desktop App
- Follows Omarchy's live theme & Hyprland window rounding (with a clean standalone dark fallback).
- Built-in **English** and **Português (Brasil)** selector in Settings (synced live to the GUI and in-game `F7` overlay).
- Keyboard-first UX, live logs, command preview, and an environment **Doctor**.

---

## Install

> Requires a working Vulkan driver + loader. See [requirements.md](requirements.md) for per-distro packages.

```sh
git clone https://github.com/Darkiu1337/migaki-linux.git && cd migaki-linux
./install.sh              # full setup: deps, GUI, shaders, upscaler, runners, desktop entry
./install.sh --ask        # interactive prompts for optional components
./install.sh --check-only # audit dependencies without modifying anything
```

Launch with:

```sh
migaki-gui                # Qt 6 Quick desktop app
migaki                    # interactive TUI / CLI
```

To remove deployed files (without touching your game library or config):

```sh
./uninstall.sh
```

---

## Shortcuts

| Key | Action |
|---|---|
| `Space` | Launch or stop selected game |
| `U` | Launch unfiltered A/B comparison |
| `N` | Add a new game |
| `/` | Search library |
| `↑` / `↓` | Previous / next game |
| `1` – `4` | Switch tabs *(Shaders & Upscale, Runner Tools, System & Translation, Logs)* |
| `D` | Open System Doctor |
| `,` | Open Settings |
| `?` | Toggle shortcuts help |
| `F7` *(in-game)* | Toggle RPG Maker Live Editor overlay |
| `Q` | Quit |

---

## Troubleshooting & Docs

```sh
migaki doctor             # audit shaders, runners, upscaler, translation, and GUI
migaki-gui --diagnose     # print paths/theme info and run headless self-test
MIGAKI_DEBUG=1 migaki-gui # keep full shell traces in the launch log
```

- [docs/translate.md](docs/translate.md) — Live VN translation & text hooking guide
- [docs/limits.md](docs/limits.md) — Known constraints and engine notes
- [requirements.md](requirements.md) — Distro package prerequisites

---

## Repository Layout

| Path | Role |
|---|---|
| `gui/` | C++17 / Qt 6 Quick frontend, live theme, `en`/`pt-BR` i18n, and offscreen QtTest suite |
| `core/` | Shared Python backend: library store, engine detection, command builder, upscale profiles, RPG Maker & Ren'Py tools |
| `scripts/` | Runner scripts (`proton`, `rpgmaker`, `native`, `gamescope`), TUI, and environment doctor |
| `shaders/` | Self-contained Anime4K Restore + 3D Clear `.fx` shaders and generator |
| `gamescope/` | Pinned gamescope build script, CuNNy NVL compute shaders, and shutdown patches |
| `translate/` | Text hookers, WebSocket bridge, DeepL translator, and overlay textbox |
| `tests/` | Python unit test suite (`test_core.py`, `test_tools.py`) |

---

<details>
<summary><strong>Attributions</strong></summary>

- **Anime4K** algorithm, shaders, and trained weights — [bloc97/Anime4K](https://github.com/bloc97/Anime4K) (MIT)
- **Magpie** HLSL port structure — [Blinue/Magpie](https://github.com/Blinue/Magpie)
- **vkBasalt** Vulkan post-processing layer — [DadSchoorse/vkBasalt](https://github.com/DadSchoorse/vkBasalt)
- **gamescope** micro-compositor — [ValveSoftware/gamescope](https://github.com/ValveSoftware/gamescope)
- **CuNNy** neural upscaling shaders — [funnyplanter/CuNNy](https://github.com/funnyplanter/CuNNy)
- **rpgmaker-linux** & **NW.js** — [bakustarver/rpgmakermlinux-cicpoffs](https://github.com/bakustarver/rpgmakermlinux-cicpoffs) · [nwjs/nw.js](https://github.com/nwjs/nw.js)
- **umu-launcher**, **Proton-CachyOS**, **DXVK**, **VKD3D-Proton**, **Steam Runtime** — [Open-Wine-Components/umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) · [CachyOS/proton-cachyos](https://github.com/CachyOS/proton-cachyos) · [doitsujin/dxvk](https://github.com/doitsujin/dxvk) · [HansKristian-Work/vkd3d-proton](https://github.com/HansKristian-Work/vkd3d-proton) · [ValveSoftware/steam-runtime](https://github.com/ValveSoftware/steam-runtime)
- **MangoHud** — [flightlessmango/MangoHud](https://github.com/flightlessmango/MangoHud)
- **unrpyc** — [CensoredUsername/unrpyc](https://github.com/CensoredUsername/unrpyc)

</details>
