# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Clicking a notification now focuses the window of the app that sent it (and runs the notification's default action), from both the popup and the notification center.
- Opt-in **Gentle Shell** component: installs the [Gentle Shell desktop](https://github.com/Gentleman-Programming/gentle-shell-gpui) from its latest GitHub release (SHA-256 verified, x86_64 only) into `~/.local/share/gentle-shell-gpui` with a menu entry, plus the `gentle-shell` agent (`gentle-pi`) via npm into `~/.local`. On first launch the app's own setup finishes the configuration.

### Changed

- The computer no longer suspends after 20 minutes of inactivity. hypridle still locks the screen after 10 minutes and turns it off after 15; `config/hypr/hypridle.conf` shows how to bring idle suspend back.

### Fixed

- The wallpaper selector showed no wallpapers with the Convex bar at the bottom, because the drawer's height binding was broken by conditional anchors at startup. The Convex and Island bars now position with `y` instead of switching top/bottom anchors.

## [1.0.0] - 2026-12-10

First public release of Mixtap3.

### Added

- **Bar at the bottom**: the bar can be placed at the bottom of the screen (Settings > Bar > Position). The sidebar, launcher, clipboard and wallpaper selector follow the new edge.

- **Browser playback in the media widget**: the media widget also shows what plays in Firefox, Chromium, Brave and other browsers that publish MPRIS when your configured player is idle, and keeps showing it while paused. Controls the browser does not support (shuffle, repeat, previous, next) are disabled. Can be turned off in Settings > Integrations ("Show browser media").

- **Wallpaper selector source switcher**: the wallpaper picker now has a Wallcrad/Wallspic/Wallhalla switch. Wallspic serves the `album/3840x2160` collection (plus text search) through a new `wallspic.py` helper speaking the same paginated TSV protocol, with infinite scroll where the source paginates; the colour filter row only applies to Wallcrad. Wallhalla returns as the original single-shot catalogue source, adapted to the shared protocol with local query filtering.

- **Ideas fresh-install evaluation and promotion**: every Ideas plan now ends with an install trailer (installable or not, a reason and the files a fresh install consumes). An installable card can be marked **Guardar en instalación**, and after a successful implementation the listed files are copied into the Mixtap3 checkout and committed there with `git commit-tree`/`update-ref`, leaving unrelated staged changes alone. The detail panel shows the verdict, the files and the promotion result; `save-install <id> on|off` exposes it from the command line. See `docs/IDEAS.md`.

- **Audio device selector**: dropdowns under the volume and microphone sliders of the Control Center to choose the output and the input device.

- **Ideas drag & drop and run outcomes**: idea cards can be dragged between columns to run the same steps as the buttons (Ideas to Plan generates a plan, Plan to Accepted accepts it, Accepted to Done implements it); invalid drops snap back and running cards cannot be dragged. Columns and cards use status-derived accent colours, and a result pill shows a successful or failed implementation, including a failed run that stays in Accepted. See `docs/IDEAS.md`.

- **Ideas language and Markdown preview**: the plan language of the Ideas board is configurable (Spanish by default, or English) and the plan and result are shown as a Markdown preview, with a button to switch back to plain text. See `docs/IDEAS.md`.

- **Ideas board** (`ideas`, opt-in, AI section): a Kanban window in the shell (`CTRL + ALT + I`, also in the launcher) with Ideas, Plan, Accepted, Rejected and Done columns. Each idea can be handed to an installed AI agent (Claude Code, OpenCode, Codex or Gemini CLI) that first writes a plan and, once you accept it, implements it in the project directory you chose (or a private scratch folder). See `docs/IDEAS.md`.

- **Bar layout editor**: Settings > Bar has a drag-and-drop board (in the spirit of Serpantinum's editor) to move bar widgets between the left, center and right zones of the Convex and Island bars, or hide them in Available. Widgets lift and follow the pointer, a gap opens where they will land, and every drop applies live to the bar; widgets can also be moved with the keyboard or a right-click menu. Island can show several modules at once (for example Music and Control Center side by side). Existing Island settings (right island modules, workspaces and tray toggles) are migrated automatically.

- **Smart home login, light colours and shutdown hook**: when no device is configured, the Smart home window asks for the Smart Life User Code and shows the login QR code right in the window (the login environment is set up automatically, also by the installer). Synced lights can follow the wallpaper accent, its complementary colour or a custom colour, and a new `mixtap3-tuya-shutdown.service` turns the lights off on poweroff and reboot (toggle "Turn lights off on shutdown").

- **New CachyOS installer**: the clean CachyOS install is now the repository's own `os/cachyos-install.sh`, a menu-driven installer in the spirit of archinstall: a main menu with every section and its current value, gum when available (falling back to whiptail/dialog), and an install screen with the oarpy logo and wordmark that fills with colour as the install advances, with command output hidden in the log. The bootstrap uses it instead of the pinned gist and drives it through `CACHYOS_NO_REBOOT`, `CACHYOS_ROOT_FILE` and `CACHYOS_SKIP_NET_CHECK`; `MIXTAP3_OS_SCRIPT_URL` still runs another script.

- **Elcat Studio** (opt-in, applications section): the installer builds and installs [Elcat Studio](https://github.com/oarpy/elcat-studio), an app to preview, adjust and record Elgato cameras, from its Git repository with its own PKGBUILD (`makepkg -si`), including its menu entry and udev rule. The clone lives in `~/.cache/mixtap3/elcat-studio`, and `mixtap3 update` rebuilds it only when the branch its PKGBUILD builds has new commits.
- **Tuya devices (opt-in)**: new `tuya` component that controls Tuya wifi lights and robot vacuums locally through `python-tinytuya`, with a `mixtap3_tuya.py` helper (`status`, `light`, `vacuum`, `sync-theme`, `config`, `import`) that reads device keys from `~/.config/mixtap3/tuya.json` (mode 0600). Lights can optionally follow the wallpaper accent after every theme change (off by default, toggle in the widget). Enable it with `+tuya`; see `docs/SMART_HOME.md`.
- **Tuya QR login**: `tuya_qr_login.py` fetches the Tuya local keys by scanning a Smart Life QR code (Tuya's official sharing SDK, no developer account) and writes a `devices.json` (0600) that `mixtap3_tuya.py import` reads; see `docs/SMART_HOME.md`.
- **Free OpenCode models for the agent kit**: OpenCode agents now map to free OpenCode models by tier instead of Anthropic ids — Muse Ember 1.1 Free (orchestrator/architect), DeepSeek V4.1 Flash Free (coder/reviewer) and Nemotron 3.5 Lightning Free (scout/runner) — so the kit works with OpenCode without paid models.

- **RGB & Fans component** (`hwcontrol`, opt-in): new `system` component that installs CoolerControl and OpenRGB, enables `coolercontrold`, adds the user to the `i2c` group and loads the NCT6687 DKMS driver when no motherboard fan controller is detected. Adds a "Fans & RGB" page to the Control Center (gated by the component) with per-fan speed sliders (manual % or back to the hardware automatic curve) and per-device RGB mode/colour controls; saved RGB settings are re-applied at login by the `mixtap3-hwcontrol` user service. An `mixtap3-openrgb-server` user service keeps the OpenRGB SDK server running, so mode/colour changes apply in milliseconds instead of waiting for a full device re-detection on every click.

- **Logo installer screen**: `mixtap3 install` and `mixtap3 update` show the Mixtap3 logo from the README (the cassette mark with turning reels, drawn with half blocks, next to the MIXTAP3 wordmark) that fills with colour from left to right as the work progresses, with the current step and a one-line activity hint underneath. All command output goes to `~/.local/state/mixtap3/install.log` instead of the screen, and commands get no terminal input, so a hidden prompt can never hang the install. Set `MIXTAP3_VERBOSE=1` to see every command. It is skipped for dry runs, piped output, small terminals, `TERM=dumb`, `NO_COLOR` and `MIXTAP3_PLAIN=1`.

- **Clean CachyOS install from the bootstrap**: `bootstrap.sh` first offers a clean install of the operating system. It downloads the minimal CachyOS TUI installer (pinned and checked against its SHA-256; `MIXTAP3_OS_SCRIPT_URL` picks another script, `--os-install` skips the question) and runs it with its own reboot question skipped, then offers to install Mixtap3 into the new system straight from the live ISO through `arch-chroot`, without rebooting in between. Before it starts, the bootstrap checks that the CachyOS mirrors are reachable, with retries, several mirrors and an IPv4 fallback, and explains what is wrong when they are not; the pinned installer revision does the same check, and the one-shot check of older revisions, which could abort on a working network, is skipped.

- **Browser and AI agents in the selector**: new opt-in sections for Zen Browser (`zen-browser-bin`), Claude Code, Claude Desktop and OpenCode. Opt-in components stay off until chosen and are saved as `+id` lines in the preferences. `SUPER + B` opens Zen when it is installed.

- **Engram memory and the Mixtap3 agent kit**: picking an AI agent installs [Engram](https://github.com/Gentleman-Programming/engram), connects its MCP server to every selected agent, and deploys the Mixtap3 agents (orchestrator and architect on Opus, coder and reviewer on Sonnet, scout and runner on Haiku), nine skills and shared instructions. The same kit lives in the repository's `.claude/` folder for contributors. See `docs/AI.md`.

- **SDDM enabled by the installer**: the SDDM component now enables `sddm.service` (replacing another display manager), so the next boot opens the Mixtap3 login screen.

- **Random default wallpaper**: the installer picks a random wallpaper from `~/Pictures/Wallpapers`, generates its colour scheme, and Quickshell shows it on the first login.

- **Preloaded wallpapers**: the installer fills `~/Pictures/Wallpapers` with the [shell-wallpapers](https://github.com/ilyamiro/shell-wallpapers) collection. The download is verified with SHA256SUMS, skipped when the folder already has images, never overwrites files and never fails the install. Opt out with `MIXTAP3_NO_WALLPAPERS=1`.

- **Wallcrad wallpaper search**: the wallpaper selector now browses Wallcrad's API page by page, with server-side text search and a 29-colour filter; when the original download is blocked by Turnstile it falls back to the public preview file.

### Changed

- `Ctrl + Alt + C` now opens Claude Desktop; the calendar stays available from the bar clock.

### Fixed

- **Package Manager**: `python-pyte` is now installed by the installer and updater, so the integrated console works.
