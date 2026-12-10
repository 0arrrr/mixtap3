---
name: mixtap3-installer
description: The Mixtap3 installer and updater - bootstrap.sh (including the CachyOS clean install and the arch-chroot install from the live ISO), the Rust CLI pipelines in cli/src, the logo screen that hides command output, dry runs and tests. Use when changing how Mixtap3 is installed or updated, adding an install step, or debugging an installation.
---

# Installer and updater

## Entry points

- `bootstrap.sh`: first contact. Optionally runs the CachyOS TUI installer
  (`DEFAULT_OS_SCRIPT_URL` pinned to a gist revision plus
  `DEFAULT_OS_SCRIPT_SHA256`; update both together, or
  `MIXTAP3_OS_SCRIPT_URL`). It is sourced through a small runner that skips
  its reboot and reads back its root partition (`os_script_chains`,
  `write_os_runner`), then the bootstrap can install Mixtap3 into the new system from
  the live ISO with `arch-chroot` as the new user (temporary NOPASSWD sudoers
  rule, removed on exit, `MIXTAP3_CHROOT=1`). Otherwise it clones the repo into
  `~/.mixtap3`, builds the CLI into `~/.local/bin` and runs `mixtap3 install`.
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

## Checks

```
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace            # as a normal user, not root
python -m unittest discover -s tests -v
bash -n bootstrap.sh install.sh update.sh lib/*.sh
shellcheck --severity=error bootstrap.sh install.sh update.sh lib/*.sh
```

Try a change safely with `mixtap3 install --dry-run --no-input`.
