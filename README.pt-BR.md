<div align="center">
  <img src="gui/src/migaki.svg" width="72" alt="Migaki" />
  <h1>Migaki (磨き)</h1>
  <p><strong>Launcher nativo para Linux para Visual Novels, RPG Maker, Ren'Py e jogos Windows/Linux — com shaders neurais, upscale, ferramentas de engine e tradução ao vivo.</strong></p>
  <p>
    <a href="README.md">English</a> · <strong>Português (Brasil)</strong>
  </p>
  <p>
    <a href="#instalação"><img src="https://img.shields.io/badge/plataforma-Linux-1f6feb?style=flat-square" alt="Linux" /></a>
    <img src="https://img.shields.io/badge/GUI-Qt%206%20Quick-41cd52?style=flat-square" alt="Qt 6 Quick" />
    <img src="https://img.shields.io/badge/gráficos-Vulkan%20%7C%20DXVK%20%7C%20Zink-e34c26?style=flat-square" alt="Vulkan | DXVK | Zink" />
    <img src="https://img.shields.io/badge/i18n-EN%20%7C%20pt--BR-8957e5?style=flat-square" alt="EN | pt-BR" />
    <a href="LICENSE"><img src="https://img.shields.io/badge/licença-MIT-6e7681?style=flat-square" alt="Licença MIT" /></a>
  </p>
  <p>
    <a href="#comparação">Comparação</a> ·
    <a href="#capturas-de-tela">Capturas</a> ·
    <a href="#recursos">Recursos</a> ·
    <a href="#instalação">Instalação</a> ·
    <a href="#atalhos">Atalhos</a> ·
    <a href="#documentação-e-diagnóstico">Docs</a>
  </p>
</div>

---

## Comparação

*Anime4K Restore L em 1080p — traços mais limpos, gradientes suaves e menos artefatos de compressão na resolução nativa.*

| Jogo | Desligado | **Restore L** |
|---|---|---|
| Daily Lives of My Countryside *(RPG Maker)* | ![off](docs/assets/daily-off.png) | ![filtered](docs/assets/daily-filtered.png) |
| Useless Princess & the Village Renovation *(RPG Maker)* | ![off](docs/assets/princess-off.png) | ![filtered](docs/assets/princess-filtered.png) |
| Ochiru Hitozuma *(KiriKiri / Proton)* | ![off](docs/assets/ochiru-off.png) | ![filtered](docs/assets/ochiru-filtered.png) |

## Capturas de Tela

| Shaders e Upscale | Upscale (CuNNy / Anime4K / FSR / NIS) |
|---|---|
| ![Shaders e Upscale](docs/assets/app-shaders.png) | ![Upscale](docs/assets/app-upscale.png) |
| **Ferramentas (MangoHud, RPG Maker, Ren'Py)** | **Sistema e Tradução ao Vivo** |
| ![Ferramentas](docs/assets/app-tools.png) | ![Sistema e Tradução](docs/assets/app-system.png) |

---

## Recursos

| Área | Destaques |
|---|---|
| **Shaders** | Controle independente via `vkBasalt` ou `gamescope --reshade-effect`. **Anime4K Restore** (`S / M / L / VL / UL`), **Restore Suave** (`Soft_S`–`Soft_UL`) e **3D** (`Clear`, `Clear_Vivid`, `Clear_AA`). |
| **Upscale** | `gamescope` com patches e **CuNNy NVL** (`4x12`, `4x16`, `4x24`, `8x32`), **Anime4K CNN UL**, **AMD FSR 1.0**, **NIS**, `Pixel`, `Bilinear` e `Mais próximo`. Perfil de resolução por jogo, `gamescope_args` e **Forçar captura do cursor**. |
| **FPS e A/B** | Limite de FPS (`Desligado`, `VSync`, `30 / 60 / 90 / 120 / 144`, `Personalizado`) e **comparação A/B** sem filtros em um clique (`U`). |
| **Runners** | **Proton** (`umu-run`, DXVK/VKD3D, novo WoW64, toggle `PROTON_ENABLE_WAYLAND`, prefixo compartilhado ou isolado, locale seguro), **RPG Maker MV/MZ** (runtime NW.js compartilhado, `package.json` automático, tela cheia no gamescope) e **Nativo Linux** (Vulkan ou OpenGL via Zink). |
| **Detecção e GPU** | Detecta engines e múltiplos executáveis/patches (ex.: `Game_en.exe` vs `Game.exe`), reparo de caminho ausente e seleção automática de dGPU via DRM sysfs (sem acordar GPUs suspensas). |
| **MangoHud** *(qualquer runner)* | Predefinições rápidas, métricas individuais (FPS, gráfico de frametime, GPU/CPU, RAM/VRAM, temperaturas, consumo), posição, fonte/opacidade e `MANGOHUD_CONFIG` bruto. |
| **Ferramentas RPG Maker** | Reversíveis com backup: **Live Editor & Trainer** (GUI + overlay **`F7`** no jogo), **Decriptador de Assets** (recuperação de chave, preserva estrutura), plugins de QoL (Ocultar texto `H`, impedir `Alt` pular diálogo, 100 slots de save) e reparo de `package.json`. |
| **Ferramentas Ren'Py** *(Linux e Proton)* | **UnRenPy** (extrator `.rpa`, descompilador `.rpyc` `unrpyc` embutido, ajustes de console/dev/rollback/skip), **URM**, **Editor de Caixa de Texto ao Vivo** (`Shift+T` / `F8`) e seletor de `RENPY_RENDERER`. |
| **Tradução ao Vivo** | **Textractor** (x86/x64), **Tyrano/Electron CDP** e ponte JS para **RPG Maker** → DeepL CDP → caixa de texto flutuante, com glossário de nomes, memória de contexto e status da sessão na GUI. |
| **App Desktop e CLI** | **Qt 6 Quick** acompanhando tema do Omarchy e arredondamento do Hyprland (tema escuro próprio fora dele), seletor `EN` / `pt-BR` sincronizado ao `F7`, logs em tempo real, prévia de comando, **Diagnóstico** e TUI/CLI `migaki`. |

---

## Instalação

> Requer driver e loader Vulkan funcionais. Veja [requirements.md](requirements.md) para os pacotes por distro.

```sh
git clone https://github.com/Darkiu1337/migaki-linux.git && cd migaki-linux
./install.sh              # dependências, GUI, shaders, gamescope, runners e atalho
./install.sh --ask        # confirma cada componente opcional
./install.sh --check-only # audita dependências sem alterar nada
```

Uso:

```sh
migaki-gui                # aplicativo desktop Qt 6 Quick
migaki                    # TUI / CLI interativa (list, add, launch, detect, edit, upscale, doctor)
```

Desinstalação (preserva biblioteca e configurações; use `--remove-runtime` para remover também runtimes baixados):

```sh
./uninstall.sh --dry-run
./uninstall.sh
```

---

## Atalhos

| Tecla | Ação | Tecla | Ação |
|---|---|---|---|
| `Espaço` | Iniciar / parar jogo selecionado | `1` – `4` | Alternar abas |
| `U` | Comparação A/B sem filtros | `D` | Diagnóstico do Sistema |
| `N` | Adicionar jogo | `,` | Configurações |
| `/` | Pesquisar na biblioteca | `?` | Ajuda de atalhos |
| `↑` / `↓` | Jogo anterior / próximo | `Q` | Sair |
| `F7` *(no jogo)* | Overlay Live Editor RPG Maker | `Shift+T` / `F8` *(Ren'Py)* | Editor de Caixa de Texto |

---

## Documentação e Diagnóstico

```sh
migaki doctor             # audita shaders, runners, gamescope, tradução e GUI
migaki-gui --diagnose     # exibe caminhos/tema e executa auto-teste headless
MIGAKI_DEBUG=1 migaki-gui # mantém trace completo dos scripts no log
```

- [docs/translate.md](docs/translate.md) — Guia de tradução ao vivo e hooking de VNs
- [docs/limits.md](docs/limits.md) — Limitações conhecidas e notas por engine
- [requirements.md](requirements.md) — Pré-requisitos de pacotes por distribuição

## Estrutura

| Caminho | Função |
|---|---|
| `gui/` | App C++17 / Qt 6 Quick, tema ao vivo, catálogos `en` / `pt-BR` / `pt`, testes QtTest offscreen |
| `core/` | Backend Python compartilhado: biblioteca, detecção, comandos, perfis de upscale e ferramentas de engine |
| `scripts/` | Runners (`proton`, `rpgmaker`, `native`, `gamescope`), TUI/CLI e Diagnóstico |
| `shaders/` | Shaders `.fx` autocontidos (Anime4K Restore + 3D Clear) e gerador |
| `gamescope/` | Script de build fixado, shaders compute CuNNy NVL e patches de encerramento |
| `translate/` | Hookers de texto, ponte WebSocket, tradutor DeepL CDP e caixa de texto flutuante |
| `tests/` | Suíte de testes unitários Python |

<details>
<summary><strong>Créditos e Atribuições</strong></summary>

- **Anime4K** — [bloc97/Anime4K](https://github.com/bloc97/Anime4K) (MIT)
- **Magpie** (estrutura de port HLSL) — [Blinue/Magpie](https://github.com/Blinue/Magpie)
- **vkBasalt** — [DadSchoorse/vkBasalt](https://github.com/DadSchoorse/vkBasalt)
- **gamescope** — [ValveSoftware/gamescope](https://github.com/ValveSoftware/gamescope)
- **CuNNy** — [funnyplanter/CuNNy](https://github.com/funnyplanter/CuNNy)
- **rpgmaker-linux** e **NW.js** — [bakustarver/rpgmakermlinux-cicpoffs](https://github.com/bakustarver/rpgmakermlinux-cicpoffs) · [nwjs/nw.js](https://github.com/nwjs/nw.js)
- **umu-launcher**, **Proton-CachyOS**, **DXVK**, **VKD3D-Proton**, **Steam Runtime** — [Open-Wine-Components/umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) · [CachyOS/proton-cachyos](https://github.com/CachyOS/proton-cachyos) · [doitsujin/dxvk](https://github.com/doitsujin/dxvk) · [HansKristian-Work/vkd3d-proton](https://github.com/HansKristian-Work/vkd3d-proton) · [ValveSoftware/steam-runtime](https://github.com/ValveSoftware/steam-runtime)
- **MangoHud** — [flightlessmango/MangoHud](https://github.com/flightlessmango/MangoHud)
- **unrpyc** — [CensoredUsername/unrpyc](https://github.com/CensoredUsername/unrpyc)

</details>
