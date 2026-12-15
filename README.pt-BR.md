<div align="center">
  <img src="gui/src/migaki.svg" width="76" alt="Migaki" />
  <h1>Migaki (磨き)</h1>
  <p><strong>Launcher nativo para Linux com pipeline de shaders/upscale, ferramentas de engine e tradução ao vivo para Visual Novels, RPG Maker, Ren'Py e jogos Windows/Linux.</strong></p>
  <p>
    <a href="README.md">English</a> &nbsp;·&nbsp; <strong>Português (Brasil)</strong>
  </p>
  <p>
    <a href="#instalação"><img src="https://img.shields.io/badge/plataforma-Linux-1f6feb?style=flat-square" alt="Linux" /></a>
    <img src="https://img.shields.io/badge/GUI-Qt%206%20Quick-41cd52?style=flat-square" alt="Qt 6 Quick" />
    <img src="https://img.shields.io/badge/gráficos-Vulkan%20%7C%20DXVK%20%7C%20Zink-e34c26?style=flat-square" alt="Vulkan" />
    <img src="https://img.shields.io/badge/idiomas-EN%20%7C%20pt--BR-8957e5?style=flat-square" alt="EN | pt-BR" />
  </p>
</div>

---

## Prévia Visual

*Anime4K Restore L em 1080p — traços mais limpos, gradientes suaves e menos artefatos de compressão sem alterar a resolução.*

| Jogo | Desligado | **Restore L** |
|---|---|---|
| Daily Lives of My Countryside *(RPG Maker)* | ![off](docs/assets/daily-off.png) | ![filtered](docs/assets/daily-filtered.png) |
| Useless Princess & the Village Renovation *(RPG Maker)* | ![off](docs/assets/princess-off.png) | ![filtered](docs/assets/princess-filtered.png) |
| Ochiru Hitozuma *(KiriKiri / Proton)* | ![off](docs/assets/ochiru-off.png) | ![filtered](docs/assets/ochiru-filtered.png) |

[![Demonstração de uso — gameplay com filtro (Restore L)](docs/assets/usage-poster.jpg)](docs/assets/usage.mp4)

---

## Principais Recursos

### Shaders, Upscale e Controle de FPS
- **Controles independentes de Shaders e Upscale**, organizados em menus expansíveis por família:
  - **Shaders**: **Anime4K Restore** (`S / M / L / VL / UL`), **Anime4K Restore Suave** (`Soft_S`–`Soft_UL` para artes com serrilhado ou reduzidas) e **3D** (`Clear`, `Clear_Vivid`, `Clear_AA`).
  - **Upscale**: **CuNNy** (`4x12`, `4x16`, `4x24`, `8x32` NVL), **Anime4K** (`CNN UL`), **Espacial** (`AMD FSR 1.0`, `NVIDIA Image Scaling`) e **Clássico** (`Pixel`, `Bilinear`, `Mais próximo`), com perfil de resolução por jogo.
- **Comparação A/B** — abra qualquer jogo sem filtros em um clique (`U`).
- **Limite de FPS flexível** — `Desligado`, `VSync`, presets rápidos (`30 / 60 / 90 / 120 / 144`) ou valor `Personalizado`, centralizados em um card próprio; o overlay **MangoHud** opcional fica em Ferramentas.

### Runners Inteligentes e Múltiplos Executáveis
- **Três runners**: **Proton** (`umu-run`, DXVK/VKD3D, Wine WoW64 para jogos 32-bit, prefixo compartilhado ou isolado, seleção de idioma/locale), **RPG Maker MV/MZ** (`rpgmaker-linux`) e **Nativo Linux** (Vulkan direto ou OpenGL via Zink).
- **Detecção automática e seletor de Alvo de execução**: identifica launchers `.sh`, pastas RPG Maker e `.exe`s do Windows — e detecta jogos com múltiplos executáveis ou patches (como `Game_en.exe` junto do `Game.exe`), permitindo alternar o alvo em um clique mantendo todas as ferramentas da engine ativas.
- **Pronto para GPUs híbridas**: prioriza automaticamente a GPU dedicada via sysfs sem acordar dGPUs suspensas na interface.
- **Runtime NW.js compartilhado para RPG Maker**: todos os jogos rodam a partir de um único `package.json` do wrapper (ajustado a cada inicialização), então o jogo só precisa ter um `package.json` na raiz para a detecção de engine — o Migaki cria um mínimo automaticamente quando um repack não traz esse arquivo.

### Ferramentas Integradas por Engine *(reversíveis, com backup automático)*
- **Overlay MangoHud *(qualquer runner)*** — um interruptor em Ferramentas com predefinições rápidas, métricas individuais (FPS, gráfico de frametime, GPU/CPU, RAM/VRAM, temperaturas, consumo), posição, tamanho da fonte, opacidade do fundo e repasse bruto de `MANGOHUD_CONFIG`.
- **RPG Maker MV / MZ**:
  - **Live Editor & Trainer** — editor em tempo real via WebSocket na GUI e overlay **`F7`** dentro do jogo (vencer/fugir da batalha, invencibilidade, HP/MP/TP/atributos do grupo, ouro/itens/armas/armaduras, switches e variáveis, teleporte/noclip/velocidade, save/debug).
  - **Decriptador de Assets** — decripta imagens e áudios por pasta mantendo a estrutura original de diretórios (com detecção automática da chave e recuperação via cabeçalho PNG).
  - **Plugins de Qualidade de Vida** — Ocultar caixa de texto (`H`), impedir `Alt` de pular diálogos e 100 slots de save manual.
- **Ren'Py *(Linux e Proton)***:
  - **UnRenPy** — extrator nativo de `.rpa`, descompilador `.rpyc` (`unrpyc` embutido) e ajustes de console/dev/rollback/skip.
  - **Universal Ren'Py Mod (URM)**, **Editor de Caixa de Texto ao Vivo** (`Shift+T` / `F8`) e seleção de `RENPY_RENDERER` por jogo.

### Tradução ao Vivo de Visual Novels
- Captura automática de texto (**Textractor** x86/x64, **Tyrano/Electron CDP** e ponte JS para **RPG Maker**) com tradução via DeepL, glossário de nomes, memória de contexto e caixa de texto flutuante. Veja [docs/translate.md](docs/translate.md).

### Interface Desktop Nativa em Qt 6 Quick
- Acompanha ao vivo o tema do Omarchy e o arredondamento do Hyprland (com tema escuro próprio fora do Omarchy).
- Seletor de idioma integrado em Configurações (**English** e **Português (Brasil)**, sincronizado ao vivo com a interface e o overlay `F7`).
- Navegação orientada a teclado, logs em tempo real, prévia de comando e **Diagnóstico** integrado.

---

## Instalação

> Requer um driver + loader Vulkan funcional. Veja [requirements.md](requirements.md) para os pacotes por distro.

```sh
git clone https://github.com/Darkiu1337/migaki-linux.git && cd migaki-linux
./install.sh              # instalação completa: dependências, GUI, shaders, upscaler, runners e atalho
./install.sh --ask        # confirma cada componente opcional interativamente
./install.sh --check-only # apenas audita dependências sem alterar nada
```

Para abrir:

```sh
migaki-gui                # aplicativo desktop Qt 6 Quick
migaki                    # interface TUI / CLI
```

Para remover os arquivos instalados (sem apagar sua biblioteca de jogos ou configurações):

```sh
./uninstall.sh
```

---

## Atalhos

| Tecla | Ação |
|---|---|
| `Espaço` | Iniciar ou parar o jogo selecionado |
| `U` | Iniciar comparação A/B sem filtros |
| `N` | Adicionar novo jogo |
| `/` | Pesquisar na biblioteca |
| `↑` / `↓` | Jogo anterior / próximo |
| `1` – `4` | Alternar abas *(Shader e upscale, Ferramentas, Sistema e tradução, Logs)* |
| `D` | Abrir Diagnóstico do Sistema |
| `,` | Abrir Configurações |
| `?` | Exibir ou ocultar ajuda de atalhos |
| `F7` *(no jogo)* | Abrir ou fechar o overlay do Live Editor de RPG Maker |
| `Q` | Sair |

---

## Diagnóstico e Documentação

```sh
migaki doctor             # audita shaders, runners, upscaler, tradução e GUI
migaki-gui --diagnose     # exibe caminhos/tema e executa auto-teste headless
MIGAKI_DEBUG=1 migaki-gui # mantém o trace completo dos scripts no log
```

- [docs/translate.md](docs/translate.md) — Guia de tradução ao vivo e hooking de VNs
- [docs/limits.md](docs/limits.md) — Limitações conhecidas e notas por engine
- [requirements.md](requirements.md) — Pré-requisitos de pacotes por distribuição

---

## Estrutura do Repositório

| Caminho | Função |
|---|---|
| `gui/` | Frontend em C++17 / Qt 6 Quick, tema ao vivo, traduções `en`/`pt-BR` e testes QtTest offscreen |
| `core/` | Backend Python compartilhado: biblioteca, detecção de engines, comandos, perfis de upscale e ferramentas RPG Maker/Ren'Py |
| `scripts/` | Runners (`proton`, `rpgmaker`, `native`, `gamescope`), TUI e diagnóstico |
| `shaders/` | Shaders `.fx` autocontidos (Anime4K Restore + 3D Clear) e gerador |
| `gamescope/` | Script de build fixado, shaders compute CuNNy NVL e patches de encerramento |
| `translate/` | Hookers de texto, ponte WebSocket, tradutor DeepL e caixa de texto flutuante |
| `tests/` | Suíte de testes unitários Python (`test_core.py`, `test_tools.py`) |

---

<details>
<summary><strong>Créditos e Atribuições</strong></summary>

- **Anime4K** (algoritmo, shaders e pesos treinados) — [bloc97/Anime4K](https://github.com/bloc97/Anime4K) (MIT)
- **Magpie** (estrutura de port HLSL) — [Blinue/Magpie](https://github.com/Blinue/Magpie)
- **vkBasalt** (camada Vulkan de pós-processamento) — [DadSchoorse/vkBasalt](https://github.com/DadSchoorse/vkBasalt)
- **gamescope** — [ValveSoftware/gamescope](https://github.com/ValveSoftware/gamescope)
- **CuNNy** (shaders neurais de upscale) — [funnyplanter/CuNNy](https://github.com/funnyplanter/CuNNy)
- **rpgmaker-linux** e **NW.js** — [bakustarver/rpgmakermlinux-cicpoffs](https://github.com/bakustarver/rpgmakermlinux-cicpoffs) · [nwjs/nw.js](https://github.com/nwjs/nw.js)
- **umu-launcher**, **Proton-CachyOS**, **DXVK**, **VKD3D-Proton**, **Steam Runtime** — [Open-Wine-Components/umu-launcher](https://github.com/Open-Wine-Components/umu-launcher) · [CachyOS/proton-cachyos](https://github.com/CachyOS/proton-cachyos) · [doitsujin/dxvk](https://github.com/doitsujin/dxvk) · [HansKristian-Work/vkd3d-proton](https://github.com/HansKristian-Work/vkd3d-proton) · [ValveSoftware/steam-runtime](https://github.com/ValveSoftware/steam-runtime)
- **MangoHud** — [flightlessmango/MangoHud](https://github.com/flightlessmango/MangoHud)
- **unrpyc** — [CensoredUsername/unrpyc](https://github.com/CensoredUsername/unrpyc)

</details>
