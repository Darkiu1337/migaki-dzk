<div align="center">
  <img src="gui/src/migaki.svg" width="72" alt="Migaki" />
  <h1>Migaki (磨き)</h1>
  <p><strong>Native Linux launcher for Visual Novels, RPG Maker, Ren'Py, and Windows/Linux games — with neural shaders, upscaling, engine tools, and live translation.</strong></p>
  <p>
    <strong>English</strong> · <a href="README.pt-BR.md">Português (Brasil)</a>
  </p>
  <p>
    <a href="#install"><img src="https://img.shields.io/badge/platform-Linux-1f6feb?style=flat-square" alt="Linux" /></a>
    <img src="https://img.shields.io/badge/GUI-Qt%206%20Quick-41cd52?style=flat-square" alt="Qt 6 Quick" />
    <img src="https://img.shields.io/badge/graphics-Vulkan%20%7C%20DXVK%20%7C%20Zink-e34c26?style=flat-square" alt="Vulkan | DXVK | Zink" />
    <img src="https://img.shields.io/badge/i18n-EN%20%7C%20pt--BR-8957e5?style=flat-square" alt="EN | pt-BR" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-6e7681?style=flat-square" alt="MIT License" /></a>
  </p>
  <p>
    <a href="#comparison">Comparison</a> ·
    <a href="#screenshots">Screenshots</a> ·
    <a href="#features">Features</a> ·
    <a href="#install">Install</a> ·
    <a href="#shortcuts">Shortcuts</a> ·
    <a href="#docs--troubleshooting">Docs</a>
  </p>
</div>

---

## Comparison

*Anime4K Restore L at 1080p — cleaner line art, calmer gradients, and fewer compression artifacts at native resolution.*

| Game | Off | **Restore L** |
|---|---|---|
| Daily Lives of My Countryside *(RPG Maker)* | ![off](docs/assets/daily-off.png) | ![filtered](docs/assets/daily-filtered.png) |
| Useless Princess & the Village Renovation *(RPG Maker)* | ![off](docs/assets/princess-off.png) | ![filtered](docs/assets/princess-filtered.png) |
| Ochiru Hitozuma *(KiriKiri / Proton)* | ![off](docs/assets/ochiru-off.png) | ![filtered](docs/assets/ochiru-filtered.png) |

## Screenshots

| Shaders & Upscale | Upscale (CuNNy / Anime4K / FSR / NIS) |
|---|---|
| ![Shaders and Upscale](docs/assets/app-shaders.png) | ![Upscale](docs/assets/app-upscale.png) |
| **Runner Tools (MangoHud, RPG Maker, Ren'Py)** | **System & Live VN Translation** |
| ![Runner Tools](docs/assets/app-tools.png) | ![System and Translation](docs/assets/app-system.png) |

---

## Features

| Area | Highlights |
|---|---|
| **Shaders** | Independent toggle via `vkBasalt` or `gamescope --reshade-effect`. **Anime4K Restore** (`S / M / L / VL / UL`), **Restore Soft** (`Soft_S`–`Soft_UL`), and **3D** (`Clear`, `Clear_Vivid`, `Clear_AA`). |
| **Upscaling** | Custom patched `gamescope` with **CuNNy NVL** (`4x12`, `4x16`, `4x24`, `8x32`), **Anime4K CNN UL**, **AMD FSR 1.0**, **NIS**, `Pixel`, `Bilinear`, and `Nearest`. Per-game resolution verdict, custom `gamescope_args`, and **Force Grab Cursor**. |
| **Frame Pacing & A/B** | FPS cap (`Off`, `VSync`, `30 / 60 / 90 / 120 / 144`, `Custom`) and one-click unfiltered **A/B launch** (`U`). |
| **Runners** | **Proton** (`umu-run`, DXVK/VKD3D, new WoW64, `PROTON_ENABLE_WAYLAND` toggle, shared/isolated prefixes, safe locale), **RPG Maker MV/MZ** (`rpgmaker-linux` shared NW.js runtime, auto `package.json`, gamescope fullscreen), and **Native Linux** (Vulkan or OpenGL via Zink). |
| **Detection & GPU** | Auto-detects engines and multi-executable patches (e.g. `Game_en.exe` vs `Game.exe`), missing-path repair, and hybrid GPU routing via DRM sysfs (never wakes suspended dGPUs). |
| **MangoHud** *(any runner)* | Quick presets, per-metric toggles (FPS, frametime graph, GPU/CPU, RAM/VRAM, temps, power), position, font/opacity, and raw `MANGOHUD_CONFIG`. |
| **RPG Maker Tools** | Reversible backups: **Live Editor & Trainer** (GUI + in-game `F7` overlay), **Asset Decrypter** (key recovery, preserves layout), QoL plugins (Hide Textbox `H`, Disable `Alt` Skip, 100 Save Slots), and `package.json` repair. |
| **Ren'Py Tools** *(Linux & Proton)* | **UnRenPy** (`.rpa` extractor, bundled `unrpyc` `.rpyc` decompiler, console/dev/rollback/skip tweaks), **URM**, **Live Textbox Editor** (`Shift+T` / `F8`), and `RENPY_RENDERER` selector. |
| **Live Translation** | **Textractor** (x86/x64), **Tyrano/Electron CDP**, and **RPG Maker** JS bridge → DeepL CDP → floating overlay textbox, with name glossary, context memory, and live session status. |
| **Desktop App & CLI** | **Qt 6 Quick** frontend following Omarchy's live theme & Hyprland rounding (dark fallback elsewhere), `EN` / `pt-BR` selector synced to `F7`, live logs, command preview, **System Doctor**, and `migaki` TUI/CLI. |

---

## Install

> Requires a working Vulkan driver and loader. See [requirements.md](requirements.md) for per-distro packages.

```sh
git clone https://github.com/Darkiu1337/migaki-linux.git && cd migaki-linux
./install.sh              # deps, GUI, shaders, gamescope, runners, desktop entry
./install.sh --ask        # prompt before optional components
./install.sh --check-only # audit dependencies without changing anything
```

Run:

```sh
migaki-gui                # Qt 6 Quick desktop app
migaki                    # interactive TUI / CLI (list, add, launch, detect, edit, upscale, doctor)
```

Uninstall (preserves your library and config; add `--remove-runtime` to also remove downloaded runtimes):

```sh
./uninstall.sh --dry-run
./uninstall.sh
```

---

## Shortcuts

| Key | Action | Key | Action |
|---|---|---|---|
| `Space` | Play / stop selected game | `1` – `4` | Switch tabs |
| `U` | Unfiltered A/B launch | `D` | System Doctor |
| `N` | Add game | `,` | Settings |
| `/` | Search library | `?` | Shortcuts help |
| `↑` / `↓` | Previous / next game | `Q` | Quit |
| `F7` *(in-game)* | RPG Maker Live Editor overlay | `Shift+T` / `F8` *(Ren'Py)* | Live Textbox Editor |

---

## Docs & Troubleshooting

```sh
migaki doctor             # audit shaders, runners, gamescope, translation, and GUI
migaki-gui --diagnose     # print paths/theme info and run headless self-test
MIGAKI_DEBUG=1 migaki-gui # keep full shell traces in the launch log
```

- [docs/translate.md](docs/translate.md) — Live VN translation & text hooking guide
- [docs/limits.md](docs/limits.md) — Known constraints and engine notes
- [requirements.md](requirements.md) — Distro package prerequisites

## Layout

| Path | Role |
|---|---|
| `gui/` | C++17 / Qt 6 Quick app, live theme, `en` / `pt-BR` / `pt` catalogs, offscreen QtTest suite |
| `core/` | Shared Python backend: library store, detection, command builder, upscale profiles, engine tools |
| `scripts/` | Runners (`proton`, `rpgmaker`, `native`, `gamescope`), TUI/CLI, and System Doctor |
| `shaders/` | Self-contained Anime4K Restore + 3D Clear `.fx` shaders and generator |
| `gamescope/` | Pinned gamescope build script, CuNNy NVL compute shaders, and shutdown patches |
| `translate/` | Text hookers, WebSocket bridge, DeepL CDP translator, and overlay textbox |
| `tests/` | Python unit test suite |

<details>
<summary><strong>Attributions</strong></summary>

- **Anime4K** — [bloc97/Anime4K](https://github.com/bloc97/Anime4K) (MIT)
- **Magpie** HLSL port structure — [Blinue/Magpie](https://github.com/Blinue/Magpie)
- **vkBasalt** — [DadSchoorse/vkBasalt](https://github.com/DadSchoorse/vkBasalt)
- **gamescope** — [ValveSoftware/gamescope](https://github.com/ValveSoftware/gamescope)
- **CuNNy** — [funnyplanter/CuNNy](https://github.com/funnyplanter/CuNNy)
- **rpgmaker-linux** & **NW.js** — [bakustarver/rpgmakermlinux-cicpoffs](https://github.com/bakustarver/rpgmakermlinux-cicpoffs) · [nwjs/nw.js](https://github.com/nwjs/nw.js)
- **umu-launcher**, **Proton-CachyOS**, **DXVK**, **VKD3D-Proton**, **Steam Runtime** — [Open-Wine-Components/umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) · [CachyOS/proton-cachyos](https://github.com/CachyOS/proton-cachyos) · [doitsujin/dxvk](https://github.com/doitsujin/dxvk) · [HansKristian-Work/vkd3d-proton](https://github.com/HansKristian-Work/vkd3d-proton) · [ValveSoftware/steam-runtime](https://github.com/ValveSoftware/steam-runtime)
- **MangoHud** — [flightlessmango/MangoHud](https://github.com/flightlessmango/MangoHud)
- **unrpyc** — [CensoredUsername/unrpyc](https://github.com/CensoredUsername/unrpyc)

</details>
