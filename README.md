<div align="center">

<img src="gui/src/migaki.svg" alt="Migaki" width="72" />

# Migaki (磨き)

**Native Linux launcher for Visual Novels, RPG Maker, Ren'Py, and Windows/Linux games — shaders, upscaling, engine tools, and live translation.**

**English** · [Português (Brasil)](README.pt-BR.md)

[![CI](https://img.shields.io/github/actions/workflow/status/Darkiu1337/migaki-dzk/ci.yml?branch=master&style=flat-square&label=CI)](https://github.com/Darkiu1337/migaki-dzk/actions)
[![Stack](https://img.shields.io/badge/stack-C%2B%2B17%20%C2%B7%20Qt%206%20%C2%B7%20Vulkan-c8323c?style=flat-square)](#install)
[![License: MIT](https://img.shields.io/badge/license-MIT-6e7681?style=flat-square)](LICENSE)

[Comparison](#comparison) · [Screenshots](#screenshots) · [Features](#features) · [Install](#install) · [Shortcuts](#shortcuts)

</div>

## Comparison

*Anime4K Restore L at 1080p — cleaner line art and fewer compression artifacts.*

| Game | Off | **Restore L** |
|---|---|---|
| Daily Lives of My Countryside *(RPG Maker)* | ![off](docs/assets/daily-off.png) | ![filtered](docs/assets/daily-filtered.png) |
| Useless Princess & the Village Renovation *(RPG Maker)* | ![off](docs/assets/princess-off.png) | ![filtered](docs/assets/princess-filtered.png) |
| Ochiru Hitozuma *(KiriKiri / Proton)* | ![off](docs/assets/ochiru-off.png) | ![filtered](docs/assets/ochiru-filtered.png) |

## Screenshots

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/app-shaders.png" alt="Shaders and Upscale tab" /><br />
      <sub><b>Shaders & Upscale</b> — Anime4K, CuNNy, FSR & FPS cap</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/app-tools.png" alt="Runner Tools tab" /><br />
      <sub><b>Runner Tools</b> — MangoHud, RPG Maker & Ren'Py tools</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/app-system.png" alt="System and Translation tab" /><br />
      <sub><b>System & Translation</b> — runner, GPU & live VN translation</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/app-settings.png" alt="Settings dialog" /><br />
      <sub><b>Settings</b> — theme, language, Proton & translation defaults</sub>
    </td>
  </tr>
</table>

## Features

| Area | Highlights |
|---|---|
| **Shaders & Upscaling** | Independent toggles for **Anime4K Restore** (`S`–`UL`), **Restore Soft**, and **3D Clear** via `vkBasalt` or `gamescope`, plus **CuNNy NVL**, **Anime4K CNN**, **FSR 1.0**, and **NIS** upscaling with FPS caps and unfiltered A/B launch (`U`). |
| **Runners & GPU** | **Proton** (`umu-run`, DXVK/VKD3D, Wayland toggle), **RPG Maker MV/MZ** (shared NW.js runtime), and **Native Linux** (Vulkan/Zink) with hybrid GPU selection. |
| **Engine Tools** | **MangoHud** presets, **RPG Maker** Live Editor (`F7`) & Asset Decrypter, **Ren'Py** UnRenPy (`.rpa`/`.rpyc`), URM, and Live Textbox Editor (`Shift+T`/`F8`). |
| **Memory Scanner** | Live value scan (exact/fuzzy), pointer scanner, hex viewer, struct dissector, value freezing, Cheat Engine `.CT` import/export, and pop-out window. |
| **Library Scanner** | Parent-folder batch discovery with smart engine directives, continuous multi-executable picker, duplicate cleanup, and auto-removal when game folders are deleted. |
| **Live Translation** | **Textractor** (x86/x64), **Tyrano/Electron**, and **RPG Maker** hooks routed to DeepL with a floating overlay textbox and name glossary. |
| **Desktop & CLI** | Native Qt 6 Quick GUI with dark/light live theme support, `EN` / `pt-BR` localization, live logs, **System Doctor**, and `migaki` TUI/CLI. |

## Install

> Requires a working Vulkan driver. See [requirements.md](requirements.md) for distro packages.

```sh
git clone https://github.com/Darkiu1337/migaki-dzk.git
cd migaki-dzk
./install.sh
```

Launch with `migaki-gui` (desktop app) or `migaki` (TUI/CLI).

<details>
<summary><b>Installer options & docs</b></summary>

| Command | Effect |
|---|---|
| `./install.sh --gui-only` | Rebuild and refresh only the Qt 6 Quick GUI and launcher |
| `./install.sh --ask` / `--check-only` | Prompt per component / audit dependencies only |
| `./uninstall.sh` | Remove installed files (keeps library & config; `--remove-runtime` removes downloaded runtimes) |
| `migaki doctor` | Audit shaders, runners, upscaler, translation, and GUI |

Guides: [docs/translate.md](docs/translate.md) · [docs/limits.md](docs/limits.md) · [requirements.md](requirements.md)

</details>

## Shortcuts

| Key | Action | Key | Action |
|---|---|---|---|
| `Space` / `U` | Play-stop / unfiltered A/B | `1` – `5` | Switch tabs |
| `N` / `S` / `/` | Add game / Scan folder / Search | `D` / `,` / `?` | Doctor / Settings / Help |
| `F7` *(in-game)* | RPG Maker Live Editor | `Shift+T` / `F8` *(Ren'Py)* | Live Textbox Editor |

<details>
<summary><b>Attributions</b></summary>

[Anime4K](https://github.com/bloc97/Anime4K) · [Magpie](https://github.com/Blinue/Magpie) · [vkBasalt](https://github.com/DadSchoorse/vkBasalt) · [gamescope](https://github.com/ValveSoftware/gamescope) · [CuNNy](https://github.com/funnyplanter/CuNNy) · [rpgmaker-linux](https://github.com/bakustarver/rpgmakermlinux-cicpoffs) · [umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) · [Proton-CachyOS](https://github.com/CachyOS/proton-cachyos) · [MangoHud](https://github.com/flightlessmango/MangoHud) · [unrpyc](https://github.com/CensoredUsername/unrpyc)

</details>

## License

MIT — see [LICENSE](LICENSE).
