<div align="center">

<img src="gui/src/migaki.svg" alt="Migaki" width="72" />

# Migaki (磨き)

**Launcher nativo para Linux de Visual Novels, RPG Maker, Ren'Py e jogos Windows/Linux — shaders, upscale, ferramentas por engine e tradução ao vivo.**

[English](README.md) · **Português (Brasil)**

[![CI](https://img.shields.io/github/actions/workflow/status/Darkiu1337/migaki-dzk/ci.yml?branch=master&style=flat-square&label=CI)](https://github.com/Darkiu1337/migaki-dzk/actions)
[![Stack](https://img.shields.io/badge/stack-C%2B%2B17%20%C2%B7%20Qt%206%20%C2%B7%20Vulkan-c8323c?style=flat-square)](#instalação)
[![License: MIT](https://img.shields.io/badge/license-MIT-6e7681?style=flat-square)](LICENSE)

[Comparação](#comparação) · [Screenshots](#screenshots) · [Recursos](#recursos) · [Instalação](#instalação) · [Atalhos](#atalhos)

</div>

## Comparação

*Anime4K Restore L em 1080p — traço mais limpo e menos artefatos de compressão.*

| Jogo | Sem filtro | **Restore L** |
|---|---|---|
| Daily Lives of My Countryside *(RPG Maker)* | ![off](docs/assets/daily-off.png) | ![filtered](docs/assets/daily-filtered.png) |
| Useless Princess & the Village Renovation *(RPG Maker)* | ![off](docs/assets/princess-off.png) | ![filtered](docs/assets/princess-filtered.png) |
| Ochiru Hitozuma *(KiriKiri / Proton)* | ![off](docs/assets/ochiru-off.png) | ![filtered](docs/assets/ochiru-filtered.png) |

## Screenshots

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/app-shaders.png" alt="Aba Shaders e Upscale" /><br />
      <sub><b>Shaders & Upscale</b> — Anime4K, CuNNy, FSR e limite de FPS</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/app-tools.png" alt="Aba Ferramentas" /><br />
      <sub><b>Ferramentas</b> — MangoHud, RPG Maker e Ren'Py</sub>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/assets/app-system.png" alt="Aba Sistema e Tradução" /><br />
      <sub><b>Sistema & Tradução</b> — runner, GPU e tradução ao vivo</sub>
    </td>
    <td align="center" width="50%">
      <img src="docs/assets/app-settings.png" alt="Configurações" /><br />
      <sub><b>Configurações</b> — tema, idioma, Proton e tradução</sub>
    </td>
  </tr>
</table>

## Recursos

| Área | Destaques |
|---|---|
| **Shaders & Upscale** | Ativação independente para **Anime4K Restore** (`S`–`UL`), **Restore Soft** e **3D Clear** via `vkBasalt` ou `gamescope`, além de **CuNNy NVL**, **Anime4K CNN**, **FSR 1.0** e **NIS** com limite de FPS e comparação A/B (`U`). |
| **Runners & GPU** | **Proton** (`umu-run`, DXVK/VKD3D, Wayland), **RPG Maker MV/MZ** (runtime NW.js compartilhado) e **Linux Nativo** (Vulkan/Zink) com seleção de GPU híbrida. |
| **Ferramentas** | Presets do **MangoHud**, Editor ao Vivo (`F7`) e Descriptografador de assets (**RPG Maker**), UnRenPy (`.rpa`/`.rpyc`), URM e Editor de Textbox (**Ren'Py**, `Shift+T`/`F8`). |
| **Scanner de Memória** | Busca ao vivo (exata/aproximada), scanner de ponteiros, visualizador hex, dissector de structs, congelamento de valores, importar/exportar `.CT` do Cheat Engine e janela destacada. |
| **Scanner de Biblioteca** | Descoberta em lote por pasta principal com diretivas inteligentes por engine, seletor contínuo de múltiplos executáveis, limpeza de duplicatas e remoção automática ao excluir a pasta do jogo. |
| **Tradução ao vivo** | **Textractor** (x86/x64), **Tyrano/Electron** e **RPG Maker** integrados ao DeepL com overlay flutuante e glossário de nomes. |
| **Desktop & CLI** | Interface nativa em Qt 6 Quick com suporte a tema escuro/claro ao vivo, `EN` / `pt-BR`, logs ao vivo, **Diagnóstico** e TUI/CLI `migaki`. |

## Instalação

> Requer driver Vulkan funcional. Veja [requirements.md](requirements.md) para pacotes por distro.

```sh
git clone https://github.com/Darkiu1337/migaki-dzk.git
cd migaki-dzk
./install.sh
```

Execute com `migaki-gui` (app desktop) ou `migaki` (TUI/CLI).

<details>
<summary><b>Opções do instalador e documentação</b></summary>

| Comando | Efeito |
|---|---|
| `./install.sh --gui-only` | Recompila e atualiza apenas a GUI Qt 6 Quick e o atalho |
| `./install.sh --ask` / `--check-only` | Confirma cada componente / audita dependências |
| `./uninstall.sh` | Remove arquivos instalados (mantém biblioteca e config; `--remove-runtime` remove runtimes) |
| `migaki doctor` | Audita shaders, runners, upscaler, tradução e GUI |

Guias: [docs/translate.md](docs/translate.md) · [docs/limits.md](docs/limits.md) · [requirements.md](requirements.md)

</details>

## Atalhos

| Tecla | Ação | Tecla | Ação |
|---|---|---|---|
| `Space` / `U` | Jogar-parar / comparação A/B | `1` – `5` | Trocar abas |
| `N` / `S` / `/` | Adicionar jogo / Analisar pasta / Buscar | `D` / `,` / `?` | Diagnóstico / Config / Ajuda |
| `F7` *(no jogo)* | Editor ao vivo RPG Maker | `Shift+T` / `F8` *(Ren'Py)* | Editor de textbox |

## Licença

MIT — veja [LICENSE](LICENSE).
