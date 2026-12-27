# Requirements

Package names are **verified on Arch/Omarchy**; the Debian/Ubuntu and Fedora
columns are best-effort from upstream packaging — corrections welcome.
`install.sh` installs what it can from these rows and falls back to a source
build or a release download where a distro has no package.

## Runtime (all runners)

| Need | Arch | Debian/Ubuntu | Fedora | Notes |
|---|---|---|---|---|
| python3 | `python` | `python3` | `python3` | JSON/config handling |
| jq | `jq` | `jq` | `jq` | TUI library |
| gum | `gum` | `.deb` from charmbracelet/gum | `gum` | TUI only |
| zenity | `zenity` | `zenity` | `zenity` | file pickers |
| vkBasalt | AUR `vkbasalt`, else source build | `vkbasalt` (Debian; Ubuntu builds from source) | `vkBasalt` | the filter runtime; `install.sh` handles all three; verify with `migaki doctor` |
| mangohud | `mangohud` | `mangohud` | `mangohud` | fps cap + overlay |
| vulkan-tools | `vulkan-tools` | `vulkan-tools` | `vulkan-tools` | `vulkaninfo` (GPU list) and `vkcube` (doctor's live test) |
| glxinfo | `mesa-utils` | `mesa-utils` | `glx-utils` | GLX renderer vendor, used by the GPU pick; on Fedora it is a subpackage of `mesa-demos` |
| pgrep / pkill | `procps-ng` | `procps` | `procps-ng` | stray-process cleanup for a relaunch |
| icoextract | `icoextract` | `python3-icoextract` (needs the `universe` component) | pip `icoextract` | game-icon extraction for the GUI |
| pciutils | `pciutils` | `pciutils` | `pciutils` | optional: `lspci` fallback for GPU detection when `/sys/class/drm` is unavailable |
| git | `git` | `git` | `git` | cloning this repo |
| curl | `curl` | `curl` | `curl` | downloads: vendor bundle, Proton, releases |
| tar | `tar` | `tar` | `tar` | extracting those downloads |

Optional desktop helpers (detected, never required): `kdialog` for the GUI's
native KDE file picker.

Filter selection needs nothing extra: the Restore variants are `.fx` files
shipped here, and the 3D **Clear** presets use vkBasalt built-ins (`cas`,
`smaa`) plus the shipped `shaders/ClearColor.fx`. `install.sh` deploys both to
the shader dir; `migaki doctor` verifies each preset renders.

## Prerequisites (not installed automatically)

* A working **Vulkan driver + loader** for your GPU — AMD/Intel: Mesa
  (`vulkan-radeon` / `vulkan-intel`); NVIDIA: your driver's Vulkan ICD. Without
  it nothing filters, and `vulkaninfo` fails. Migaki assumes a gaming-capable
  graphics stack.
* On Ubuntu, the **`universe`** component, for `python3-icoextract`.

## Per-runner optionals

| Runner | Need | Notes |
|---|---|---|
| proton | `umu-launcher` (Arch multilib — installer handles it; enable multilib if missing; the installer pre-installs the matching `lib32-vulkan-driver` provider from the detected GPU so pacman doesn't ask) or Faugus | provides `umu-run`; Steam Proton works too with adapted env |
| proton | Proton-CachyOS (verified, recommended) — offered by `./install.sh` (upstream release tarball, checksum-verified; x86_64_v3 on capable CPUs) | 32-bit D3D is handled by Wine **new WoW64** (runner default; `WINEARCH=wow64` + `PROTON_USE_WOW64=1`), so CachyOS is no longer required for it. CachyOS remains the safest verified build and is seeded as the config default (override per-launch with `--proton`; other builds like GE-Proton work too). Disable new WoW64 per game with `wow64=0` for anti-cheat titles |
| rpgmaker | `rpgmaker-linux` — offered by `./install.sh` (pinned upstream release) or the [upstream install script](https://github.com/bakustarver/rpgmakermlinux-cicpoffs) |
| native | Mesa with Zink (Mesa ≥ 23) | for the GL→Vulkan translation path |
| native | `libXmu` (`libxmu` / `libxmu6` / `libXmu`) | Ren'Py's GL renderer imports `libXmu.so.6`; without it native Ren'Py titles can't present through GL (the log shows `Unknown renderer: gl`) |

## Build-only (vkBasalt from source)

vkBasalt needs **GCC ≥ 9, X11 development files, glslang, SPIR-V headers and
Vulkan headers**:

| Distro | Packages |
|---|---|
| Arch | `meson ninja glslang spirv-headers vulkan-headers libx11 pkgconf gcc` |
| Debian/Ubuntu | `meson ninja-build glslang-tools spirv-headers libvulkan-dev libx11-dev pkg-config build-essential` |
| Fedora | `meson ninja-build glslang spirv-headers vulkan-headers libX11-devel pkgconf gcc gcc-c++` |

`install.sh` builds into `~/.local` and records `layer_dir` in `config.json`.

## GUI (C++ & Qt Quick)

The launcher GUI is a native C++17 / Qt Quick (QML) app (`gui/`) styled after
Omarchy's own desktop apps. It reads Omarchy's live theme
(`~/.local/state/omarchy/current/theme/colors.toml`), Hyprland's window
rounding via its event socket, and Omarchy's language (`en` and `pt-BR`), and
uses `xdg-desktop-portal` over D-Bus for native file/folder pickers.

| Distro | Build & runtime packages |
|---|---|
| Arch / Omarchy | `sudo pacman -S --needed base-devel cmake qt6-base qt6-declarative qt6-svg qt6-wayland` |
| Debian / Ubuntu | `sudo apt install build-essential cmake qt6-base-dev qt6-declarative-dev libqt6svg6-dev qt6-wayland qml6-module-qtquick qml6-module-qtquick-controls qml6-module-qtquick-layouts qml6-module-qtquick-templates qml6-module-qtquick-window` |
| Fedora | `sudo dnf install gcc-c++ cmake qt6-qtbase-devel qt6-qtdeclarative-devel qt6-qtsvg-devel qt6-qtwayland` |

Build and test locally:

```sh
./gui/bin/build        # compiles gui/build/migaki-gui
./gui/bin/test         # runs C++ & offscreen QML test suite
```

`install.sh` builds `gui/build/migaki-gui`, installs `~/.local/bin/migaki-gui`
as a wrapper exporting `MIGAKI_ROOT`, and writes `migaki-gui.desktop`
(`StartupWMClass=migaki-gui`). `migaki-gui --diagnose` verifies the checkout
root and core catalog offscreen.
