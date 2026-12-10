<div align="center">

<img src="./assets/logo.svg" alt="Mixtap3" width="420" />

**A modular, aesthetic Hyprland desktop environment for Arch Linux, powered by Quickshell and dynamic system-wide theming.**

<a href="#gallery">
  <img src="https://img.shields.io/badge/📸_Gallery-Explore_Styles_%26_Widgets-7f65cc?style=for-the-badge&logoColor=white" alt="View Gallery" />
</a>
<a href="https://github.com/oarpy/mixtap3/discussions">
  <img src="https://img.shields.io/badge/💬_Discussions-Ask_and_share-1f6feb?style=for-the-badge&logoColor=white" alt="Join the discussions" />
</a>

<br />
<br />

<img src="./assets/preview.webp" alt="Preview" />

</div>

## ✨ Features

- **Unique shell styles** — Switch between **Convex** (organic curved frames) and **Island** (a floating pill bar with expandable widgets).
- **Adaptive wallpaper theming** — Your bar, terminals, Neovim, GTK, Qt, SDDM, Obsidian and supported apps follow the active wallpaper in real time. On colorful wallpapers you can pick which of the dominant colors drives the accent.
- **Unified OSD and hardware controls** — Volume, microphone, brightness, keyboard locks, touchpad toggles and power alerts, integrated into the active bar style.
- **Settings center and wallpaper tools** — Starts with a preloaded wallpaper collection. Crop, align and preview wallpapers, and tune mouse, touchpad, fonts and bar appearance without editing config files.
- **Music, notifications and calendar** — Media controls with a live visualizer, grouped notifications and a calendar shared by both shell styles.
- **Smart launcher and clipboard** — App search with an inline calculator, web search prefixes, quick commands and clipboard history.
- **Pomodoro and system monitor** — Focus cycles with notifications, plus live CPU, GPU, RAM and storage metrics.
- **Gaming mode** — Strips animations, blur and borders while enabling VRR and low latency.
- **Package manager and lock screen** — A graphical Arch/AUR package store and a wallpaper-matched lock screen with PAM authentication.
- **Developer-ready terminal** — Zsh, Starship, fast directory jumping, LazyGit, kitty layouts and a theme-synced Neovim setup.
- **Battery health protection** — Optional 80% charge limit for supported laptops.

---

## 📋 Requirements

- **Arch Linux** or an Arch-based distribution.
- A normal user account. Mixtap3 refuses to run as root.
- `git`, `base-devel` and `pacman`.
- **Rust and Cargo** to build the `mixtap3` CLI.
- Python 3, `yay`/`paru` and the desktop dependencies are installed by the
  installer itself.

Install the build prerequisites first:

```bash
sudo pacman -S --needed git base-devel rust
```

> [!NOTE]
> The `rust` package provides `rustc` and `cargo`. If you already use `rustup`,
> `rust-toolchain.toml` pins a stable toolchain and the required components.

---

## 🚀 Quick Install

### One command

On Arch Linux, a fresh installation takes one command:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/oarpy/mixtap3/trunk/bootstrap.sh)"
```

The bootstrap script installs the build tools, clones Mixtap3 into
`~/.mixtap3`, builds the `mixtap3` CLI into `~/.local/bin`, saves the
repository path in `~/.config/mixtap3/repo` and starts `mixtap3 install`.
Mixtap3's zsh configuration adds `~/.local/bin` to `PATH`. If you did not
select the zsh component, or you use another shell, add it yourself and reload
the shell. For bash:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
exec bash
```

Use `bash -c "$(curl ...)"`, not `curl ... | bash`: the component selector needs
the terminal as input. To pass installer flags:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/oarpy/mixtap3/trunk/bootstrap.sh)" -- --exclude kitty,nvim
```

To audit the script or pin a version:

```bash
curl -fsSL https://raw.githubusercontent.com/oarpy/mixtap3/trunk/bootstrap.sh \
  -o /tmp/mixtap3-bootstrap.sh
MIXTAP3_REF=v2.3.0 bash /tmp/mixtap3-bootstrap.sh
```

`MIXTAP3_DIR`, `MIXTAP3_BIN_DIR`, `MIXTAP3_REPO_URL` and `MIXTAP3_REF`
override the clone directory, the CLI destination, the remote and the branch or
tag. See [docs/ADVANCED.md](docs/ADVANCED.md#bootstrap-environment-variables).

### Clean install from the CachyOS live ISO

Run the same command from the live ISO. The bootstrap first asks whether to do
a clean install of the operating system: it runs `os/cachyos-install.sh`, a
menu-driven CachyOS installer with the oarpy logo screen (manual partitioning,
kernel, CachyOS repos for your CPU, bootloader and user; `--os-install` skips
the question). When it finishes, it offers to install Mixtap3 into the new system
right away, from the ISO through `arch-chroot`, so the first boot already lands
on the Mixtap3 login screen. See [docs/INSTALL.md](docs/INSTALL.md#clean-install-from-the-live-iso).

### What the installer sets up

- A random wallpaper from `~/Pictures/Wallpapers` and its colour scheme, so
  the first login is already themed.
- SDDM enabled as the login manager (when the SDDM component is selected).
- Optional sections in the selector: **Browser** (Zen Browser) and **AI agents**
  (Claude Code, Claude Desktop, OpenCode). They are off until you pick them.
  Picking an agent also installs [Engram](https://github.com/Gentleman-Programming/engram)
  memory, connects its MCP server, and deploys the Mixtap3 agents and skills:
  Opus orchestrates, Sonnet writes code and Haiku runs the simple tasks.
  See [docs/AI.md](docs/AI.md).
- Opt-in **Tuya devices** (system section): control Tuya wifi lights and robot
  vacuums from the shell, with the lights optionally following the wallpaper accent.
  See [docs/SMART_HOME.md](docs/SMART_HOME.md).
- Opt-in **Elcat Studio** (applications section): preview, adjust and record
  Elgato cameras. It is built from [its repository](https://github.com/oarpy/elcat-studio)
  with its own PKGBUILD, takes a few minutes, and `mixtap3 update` rebuilds it
  only when its branch has new commits.
- Opt-in **Gentle Shell** (applications section): the
  [Gentle Shell desktop](https://github.com/Gentleman-Programming/gentle-shell-gpui),
  a native workspace for AI coding agents (x86_64 only). The installer downloads
  the latest release into `~/.local/share/gentle-shell-gpui` (checking its
  SHA-256), adds a menu entry, and installs the `gentle-shell` agent
  (`gentle-pi`) with npm into `~/.local`. On first launch the app's own setup
  finishes the Gentle Shell configuration. `mixtap3 update` refreshes it.

While it works, the installer shows the Mixtap3 logo filling up and keeps the
command output in `~/.local/state/mixtap3/install.log` (`MIXTAP3_VERBOSE=1`
shows everything instead).

### From a package

The packages in [`packaging/aur`](packaging/aur) install the CLI and the
configuration source under `/usr/share/mixtap3`. They are **not published on
the AUR yet** because registrations are closed; until then, build the package
from the repository:

```bash
git clone https://github.com/oarpy/mixtap3.git
cd mixtap3/packaging/aur/mixtap3-bin   # or mixtap3 / mixtap3-git
makepkg -si
```

Then deploy the desktop configuration as your normal user:

```bash
mixtap3 install
```

Once the packages are published, the same install is one command:

```bash
yay -S mixtap3       # builds the CLI from source
# or
yay -S mixtap3-bin   # prebuilt binary, no Rust toolchain needed
# or
yay -S mixtap3-git   # tracks main
```

AUR installs update with `sudo pacman -Syu`; local builds need `git pull` in the
clone and `makepkg -si` again. In both cases, finish with `mixtap3 update`. Do
**not** pass `--pull`: the source is managed by pacman. If you previously used
`bootstrap.sh`, remove the saved repository marker so the packaged copy is
used:

```bash
rm -f ~/.config/mixtap3/repo
```

See [docs/AUR.md](docs/AUR.md) for migration, uninstall and troubleshooting.

### From git

```bash
# Shallow clone to save space and time
git clone --depth 1 https://github.com/oarpy/mixtap3.git ~/.mixtap3
cd ~/.mixtap3

# Install the mixtap3 CLI (the first build downloads the Rust dependencies)
cargo install --path cli --locked

# Run the installer
mixtap3 install
```

`cargo install` puts the binary in `~/.cargo/bin`, which rustup adds to your
`PATH`. If you installed Rust from the `rust` package, make sure that directory
is in your shell configuration:

```bash
export PATH="$HOME/.cargo/bin:$PATH"   # add it to ~/.zshrc
```

As an alternative, build explicitly and copy the binary to a directory that is
already in `PATH`:

```bash
cargo build --release --locked
sudo install -Dm755 target/release/mixtap3 /usr/local/bin/mixtap3
```

`mixtap3` finds the repository automatically from the path saved by
`bootstrap.sh`, and when it is in `~/.mixtap3` (or `~/.dotfiles`). For a clone
in another location, pass `--repo <path>` or set `MIXTAP3_REPO`.

> [!IMPORTANT]
>
> - Mixtap3 is designed exclusively for **Arch Linux** distributions.
> - Run the installer as your **normal user**. It asks for `sudo` only when needed.
> - Reboot after installation so services, themes and shell changes take effect.

> [!NOTE]
> `mixtap3 install` and `mixtap3 update` run the native Rust pipelines,
> including the interactive selector, preferences, backups, themes, services
> and reloads. `./install.sh` and `./update.sh` remain compatibility
> entrypoints with the same selector, preferences and flags. If you do not want
> to install the CLI, both scripts keep working on their own.

> [!TIP]
> On first run, the interactive selector lets you keep your own Kitty, Neovim,
> Starship or other configuration. You can also choose `yay` or `paru` as the
> AUR helper; the choice is used by the installer, the updater and the Package
> Manager. See [docs/INSTALL.md](docs/INSTALL.md).

> [!TIP]
> To change components later, run `mixtap3 components edit` for the selector,
> or `mixtap3 components enable` / `disable` for individual components. Add
> `--apply` to save and update in one step. See
> [docs/COMPONENTS.md](docs/COMPONENTS.md#changing-components-with-the-cli).

---

## 🩺 Diagnostics

The CLI can inspect the environment before or after installing:

```bash
mixtap3 doctor             # human-readable report
mixtap3 doctor --packages  # also check packages.txt and packages-aur.txt
mixtap3 doctor --json      # machine-readable report for automation
```

`doctor` checks the Arch base, required tools, repository, manifest,
preferences, AUR helper, themes, services and the active Hyprland/Quickshell
session. It never changes anything.

---

## 🔄 Updating

With `mixtap3` in `PATH`, pull and update in one step:

```bash
mixtap3 update --pull
```

`--pull` runs `git pull --ff-only` and then rebuilds and reinstalls the CLI
automatically, so the command stays up to date. Use `--no-build` to skip the
rebuild. Omitting `--pull` (the default, also available as `--no-pull`) applies
the source already in the repository.

> [!NOTE]
> If you installed from a package (AUR or a local `makepkg` build), update with
> `sudo pacman -Syu` — or `git pull` and `makepkg -si` for a local build — and
> then `mixtap3 update`. Do not use `--pull`: the source is managed by pacman.
> See [docs/AUR.md](docs/AUR.md).

To update manually instead:

```bash
cd ~/.mixtap3
git pull --ff-only
cargo install --path cli --locked --force
mixtap3 update
```

> If you cloned Mixtap3 before 2.2.0, the repository may still be in
> `~/.dotfiles`. The folder name does not affect the CLI, `install.sh` or
> `update.sh`.

The updater backs up replaced files to `~/.mixtap3_backup/<timestamp>/`,
copies the updated configuration, installs new dependencies, refreshes the
`mixtap3-sddm` theme and reloads Hyprland and Quickshell. Both
`mixtap3 update` and `./update.sh` run the same native pipeline.

> [!NOTE]
> The update overwrites configuration files with the repository versions.
> Previous files are kept in the backup directory. See
> [docs/INSTALL.md](docs/INSTALL.md#restoring-a-backup) for restore commands and
> the SDDM preview command.

---

## 💬 Community

- **Questions and installation help** — [Discussions → Q&A](https://github.com/oarpy/mixtap3/discussions/categories/q-a)
- **Screenshots and customizations** — [Discussions → Show and tell](https://github.com/oarpy/mixtap3/discussions/categories/show-and-tell)
- **Release notes and launch posts** — [Discussions → Announcements](https://github.com/oarpy/mixtap3/discussions/categories/announcements)
- **Bugs and feature requests** — [Issues](https://github.com/oarpy/mixtap3/issues)

---

## 📚 Documentation

| Guide                                      | Contents                                           |
| ------------------------------------------ | -------------------------------------------------- |
| [Install and update](docs/INSTALL.md)      | Selector, preferences and partial adoption         |
| [Packaged installs](docs/AUR.md)           | Build with makepkg, update and migrate             |
| [Advanced usage](docs/ADVANCED.md)         | Non-interactive flags, dry runs and automation     |
| [Components](docs/COMPONENTS.md)           | Manifest format and runtime gating                 |
| [AI agents](docs/AI.md)                    | Claude, OpenCode, Engram memory and the agent kit  |
| [Smart home](docs/SMART_HOME.md)           | Tuya lights and robot vacuums (opt-in)             |
| [Ideas board](docs/IDEAS.md)               | Kanban of ideas planned by an AI agent (opt-in)    |
| [Post-installation setup](docs/SETUP.md)   | Avatar, wallpapers, monitors, OCR and DDC/CI       |
| [Troubleshooting](docs/TROUBLESHOOTING.md) | Logs, brightness, notifications and install errors |

---

<a id="gallery"></a>

## 🖥️ Shell Styles & Desktop Experience

Mixtap3 is designed around distinct bar architectures and a unified suite of desktop utilities. You can switch styles anytime directly from the Settings app:

### 🌟 Convex Style

The signature desktop layout. Features an organic curved bezel frame where top widgets (Control Center, Notifications, Music, Dashboard) and bottom tools (Launcher, Clipboard, Wallpaper Selector) connect directly into the screen contours.

<img src="./assets/convex.webp" alt="Convex Style Preview" />

### 🏝️ Island Style

A modern, floating pill bar with an expandable dynamic island center. Notifications, media playback, and quick controls expand smoothly from the island while preserving maximum screen real estate.

<img src="./assets/island.webp" alt="Island Style Preview" />

### 🎮 Gaming Mode

An ultra-clean, zero-overhead bar dedicated to gaming sessions. Strips away all blur, animations, and rounded frames, activating tear-free variable refresh rate (VRR) and minimal latency for maximum performance.

<img src="./assets/gaming.webp" alt="Gaming Mode Preview" />

### 📱 Standalone Applications

Deep graphical customization built natively for Arch Linux:

<table align="center">
  <tr>
    <td align="center" width="50%">
      <b>Settings App</b><br />
      <img src="./assets/settings.png" alt="Settings App" /><br />
      Complete control over wallpapers, cropping, touchpad, and desktop effects.
    </td>
    <td align="center" width="50%">
      <b>Package Manager</b><br />
      <img src="./assets/package-manager.png" alt="Package Manager" /><br />
      Searchable GUI store to inspect, install, and update Arch &amp; AUR packages.
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <b>Keybinds Cheat Sheet</b><br />
      <img src="./assets/keybinds.png" alt="Keybinds Cheat Sheet" /><br />
      Interactive shortcut browser accessible anytime with <code>Super + K</code>.
    </td>
    <td align="center" width="50%">
      <b>Pomodoro</b><br />
      <img src="./assets/pomodoro.png" alt="Pomodoro Timer Preview" /><br />
      Focus timer with configurable cycles, notifications, sound cues, and daily session tracking.
    </td>
  </tr>
</table>

### 🔒 Lock Screen

A clean, wallpaper-matched lock screen featuring PAM authentication, smooth unlock transitions, and real-time battery and system status.

<img src="./assets/lockscreen.png" alt="Lock Screen Preview" />

### 🚪 SDDM Login Screen

A dynamic, theme-synced login screen (`mixtap3-sddm`) that adapts its background to your active wallpaper in real time, featuring smooth user authentication and profile picture support.

<img src="./assets/sddm.png" alt="SDDM Login Screen Preview" />

### 🎚️ On-Screen Display (OSD)

Centralized, minimal on-screen displays integrated natively into Quickshell IPC across both Convex and Island styles. Delivers instant visual feedback for volume, microphone mute, display brightness, Caps/Num Lock keys, touchpad toggles, power notifications, and screen capture actions.

<img src="./assets/osd.webp" alt="OSD Preview" />

### 🎛️ Shell Utilities & Overlays

All desktop styles share a cohesive, shared set of utilities:

- **Notification Center**: Dedicated panel for alert history with per-app grouping, expandable stacks, and an unread badge on the bar.
- **Music & Visualizer**: Sleek media player with album artwork, live audio bars, and seek control.
- **Smart Launcher & Clipboard**: Keyboard-driven app search with calculator, web search prefixes, quick commands, and clipboard history management.
- **Calendar**: Unified calendar popup shared across Convex and Island styles.
- **System Usage**: CPU, GPU, memory, and storage monitoring with live metrics and per-disk details.
- **Screen Capture**: All-in-one screenshot tool (region/window/delay/OCR) and screen recorder.

## ⌨️ Keybinds

> [!NOTE]
> You don't need to memorize these! Press `SUPER + K` at any time to open the built-in **Keybinds Cheat Sheet** directly on your desktop.

| Shortcut          | Action              |
| :---------------- | :------------------ |
| `CTRL + ALT + D`  | Dashboard           |
| `CTRL + ALT + M`  | Music player        |
| `CTRL + ALT + N`  | Notification Center |
| `CTRL + ALT + F`  | System Usage        |
| `CTRL + ALT + C`  | Claude Desktop      |
| `CTRL + ALT + T`  | Pomodoro            |
| `CTRL + ALT + W`  | Wallpaper Selector  |
| `CTRL + ALT + H`  | Smart home (Tuya)   |
| `SUPER + V`       | Clipboard history   |
| `SUPER + S`       | Mixtap3 Settings    |
| `SUPER + ALT + L` | Toggle smart lights |

## 📜 License and Credits

This project is licensed under the [GNU General Public License v3.0](LICENSE).

### Third-Party Assets & Projects

- **Tabler Icons**: Licensed under the [MIT License](https://github.com/tabler/tabler-icons/blob/master/LICENSE).
- **Material Symbols (Google Fonts)**: Licensed under the [Apache License 2.0](https://www.apache.org/licenses/LICENSE-2.0).
- **Material GNOME Theme**: Custom fork at [t4lentles5/material-gnome-theme](https://github.com/t4lentles5/material-gnome-theme) (upstream: [SakibShahariar/material-gnome-theme](https://github.com/SakibShahariar/material-gnome-theme)), licensed under the [GNU General Public License v3.0](https://github.com/SakibShahariar/material-gnome-theme/blob/main/LICENSE).
- **tokyo-night-sddm**: Custom fork at [t4lentles5/tokyo-night-sddm](https://github.com/t4lentles5/tokyo-night-sddm) (`mixtap3-sddm`) (upstream: [rototrash/tokyo-night-sddm](https://github.com/rototrash/tokyo-night-sddm)), licensed under the [GNU General Public License v3.0](https://github.com/rototrash/tokyo-night-sddm/blob/master/LICENSE). Tailored for Mixtap3 with dynamic wallpaper background synchronization.
- **luna.nvim**: Custom fork at [t4lentles5/luna.nvim](https://github.com/t4lentles5/luna.nvim) (upstream: [WTFox/luna.nvim](https://github.com/WTFox/luna.nvim)), licensed under the [MIT License](https://github.com/WTFox/luna.nvim/blob/main/LICENSE). Tailored specifically for Mixtap3 to enable real-time dynamic palette hot-reloading and automatic Lualine synchronization.
- **Simple Icons**: Licensed under the [CC0 1.0 Universal License](https://creativecommons.org/publicdomain/zero/1.0/).
