---
name: mixtap3-installer
description: The Mixtap3 installer and updater - bootstrap.sh (including the CachyOS clean install and the arch-chroot install from the live ISO), the Rust CLI pipelines in cli/src, the logo screen that hides command output, dry runs and tests. Use when changing how Mixtap3 is installed or updated, adding an install step, or debugging an installation.
---

# Installer and updater

## Entry points

- `bootstrap.sh`: first contact. Optionally runs the CachyOS installer
  `os/cachyos-install.sh` (the copy next to the bootstrap in a checkout,
  otherwise downloaded from `raw.githubusercontent.com/<owner/repo of MIXTAP3_REPO_URL, default oarpy/mixtap3>/$REF/os/`,
  trusted like the bootstrap itself (no pinned hash);
  `os_script_choice`). `MIXTAP3_OS_SCRIPT_URL` runs another script: with the
  `CACHYOS_*` interface it is driven like ours, otherwise `os_script_chains` /
  `write_os_runner` source it with its reboot skipped. The bootstrap then
  installs Mixtap3 into the new system from the live ISO with `arch-chroot` as
  the new user (temporary NOPASSWD sudoers rule, removed on exit,
  `MIXTAP3_CHROOT=1`). Otherwise it clones the repo into `~/.mixtap3`, builds
  the CLI into `~/.local/bin` and runs `mixtap3 install`. Sourcing it from a
  file only defines the functions (the tests rely on it).
- `os/cachyos-install.sh`: the OS installer, one self-contained bash file
  (Spanish UI). Interface with the bootstrap: env `CACHYOS_NO_REBOOT=1`,
  `CACHYOS_ROOT_FILE=<path>` (root partition written on success),
  `CACHYOS_SKIP_NET_CHECK=1`. See "The CachyOS installer" below.
- `mixtap3 install | update | doctor | components` (`cli/src/cli.rs`).
- `install.sh` / `update.sh`: bash compatibility versions; they do not deploy
  the AI kit.

## Pipeline (`cli/src/install.rs::run`)

Selection (ratatui selector, `cli/src/selector.rs`) -> sudo -> AUR helper
question -> **logo screen starts** -> Packages -> System integration ->
Dotfiles -> Wallpapers (+ random default wallpaper) -> Theme and desktop ->
AI agents (`cli/src/ai.rs`) -> Apps (Elcat Studio, `cli/src/elcat.rs`,
built with the repo's PKGBUILD) -> Services (+ enable SDDM) -> summary.

`update.rs` mirrors it with Backup/Dotfiles/Packages/Theme/AI/Reload.

## Rules for new steps

- Use the `Ctx` helpers: `ctx.info/ok/warn`, `ctx.run`, `ctx.run_quiet`,
  `ctx.write_root_file` (atomic, validates sudoers). They honour `--dry-run`:
  a dry run must not change anything, not even a log file.
- Never prompt once the screen is up: stdin is `/dev/null` and all output goes
  to `~/.local/state/mixtap3/install.log`. Ask before `Cassette::start`.
- Failures in optional steps warn and continue; only broken invariants
  `bail!`. Warnings are also appended to `~/install_errors.log`.
- In a chroot (`ctx.chroot`) services are enabled, never started; there is no
  user D-Bus (use `ctx.gsettings`, `mask_user_unit`).
- Add the step's title to `INSTALL_STEPS` (weight = share of the logo,
  `tau` = how slowly it creeps) and call `ctx.section(title)`.

## The logo screen (`cli/src/cassette.rs`)

Block-character cassette + MIXTAP3 wordmark that fills left to right. It
redirects fds 0/1/2 to the log and draws on a dup of the terminal. Disabled by
`MIXTAP3_VERBOSE=1`, `MIXTAP3_PLAIN=1`, `NO_COLOR`, dry runs and small or
non-TTY terminals. Preview frames:
`MIXTAP3_PREVIEW=/tmp/frames.ans cargo test --bins preview -- --ignored`.

## The CachyOS installer (`os/cachyos-install.sh`)

- Hub menu (`hub`) over the `step_*` section editors (`step_partition`,
  `step_system`, `step_extras`, `step_locale`, `step_users`). `Instalar` only
  runs `run_install_flow` when `hub_problems` is empty (`validate_plan` errors
  plus BIOS GRUB disk, user, root password without sudo). New section: add a
  `step_*`, a `val_*` for its value and an item in `hub`.
- UI backends: every `ui_*` dispatches to `gum_*` or `wt_*` (whiptail/dialog)
  with the same contracts (tags on stdout, nonzero exit on cancel).
  `pick_backend`: gum > whiptail > dialog, `OARPY_UI` forces one, gum is
  installed with pacman only on a live ISO, as root, never in `--dry-run`.
  Draw to stderr in gum screens so `$(ui_menu ...)` works. `UI_NOTAGS=1`
  hides tags when descriptions already say it. `set_crumb` sets the header
  breadcrumb and the whiptail backtitle.
- Install screen (pure bash, `splash_*`): `do_install` runs `install_run` in a
  subshell with output to `$LOG`; `step()` appends `S<TAB>ms<TAB>title` to
  `$SPLASH_STATE` and a background `splash_loop` draws on fd 9 (/dev/tty).
  Progress comes from `SPLASH_PHASES` (prefix of the step title | weight, sum
  100 | tau): add a phase there when `install_run` gets a new `step`. Colour
  mode: truecolor, 256, 16 (TERM=linux always 16), none. Disabled by
  `splash_enabled` (dry run, verbose/plain, NO_COLOR, dumb, no tty, small).
  Never prompt while it is up. `bash os/cachyos-install.sh --splash-preview 500`
  draws a frame (`OARPY_COLS/ROWS/COLOR`).
- The logo is generated, not hand-edited: `python3 -I os/tools/make-logo.py
  image --patch os/cachyos-install.sh` rewrites the block between the
  `oarpy-logo:begin/end` markers (size a multiple of 8).
- Tests: `tests/test_os_installer.py` (sources the script, fake gum/whiptail on
  a private PATH, bootstrap `os_script_choice`).

## Checks

```
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace            # as a normal user, not root
python -m unittest discover -s tests -v
bash -n bootstrap.sh install.sh update.sh lib/*.sh os/cachyos-install.sh
shellcheck --severity=error bootstrap.sh install.sh update.sh lib/*.sh os/cachyos-install.sh
```

Try a change safely with `mixtap3 install --dry-run --no-input`.
