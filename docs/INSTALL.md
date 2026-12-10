# Install, update and partial adoption

Mixtap3 installs a set of components. Each component groups configuration
files, packages, theme appliers and reload commands. You can keep your own
configuration for some applications while using the rest of Mixtap3.

The component list lives in `config/quickshell/components.tsv`. See
[COMPONENTS.md](COMPONENTS.md) for the manifest format and the runtime gating
rules.

## Requirements

- Arch Linux or an Arch-based distribution.
- A normal user account. `mixtap3 install` and `mixtap3 update` refuse to run
  as root.
- `git`, `base-devel` and `pacman`. The installer bootstraps `yay` when it is
  missing.
- An interactive terminal for the selector. Automation and non-interactive
  usage are documented in [ADVANCED.md](ADVANCED.md).

## First install

### One command

On Arch Linux, from a fresh system:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/oarpy/mixtap3/trunk/bootstrap.sh)"
```

The bootstrap script:

0. asks whether to do a clean install of the operating system first (see
   [Clean install from the live ISO](#clean-install-from-the-live-iso));
1. installs `git`, `base-devel` and Rust when they are missing;
2. clones Mixtap3 into `~/.mixtap3` (or updates an existing clone);
3. builds the CLI and installs it in `~/.local/bin/mixtap3`;
4. saves the repository path in `~/.config/mixtap3/repo`;
5. runs `mixtap3 install` with the flags you pass.

The CLI lands in `~/.local/bin`, which Mixtap3's zsh configuration adds to
`PATH`. If you did not select the zsh component, or you use another shell, add
that directory manually and reload the shell. For bash:

```bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.bashrc
exec bash
```

Then check that the command is available:

```bash
mixtap3 --version
```

Keep the terminal attached. Use `bash -c "$(curl ...)"` instead of
`curl ... | bash`, because the component selector reads from the terminal. To
audit the script or pin a version, download it first:

```bash
curl -fsSL https://raw.githubusercontent.com/oarpy/mixtap3/trunk/bootstrap.sh \
  -o /tmp/mixtap3-bootstrap.sh
MIXTAP3_REF=v2.3.0 bash /tmp/mixtap3-bootstrap.sh
```

Useful overrides: `MIXTAP3_DIR` (clone directory), `MIXTAP3_BIN_DIR` (CLI
destination), `MIXTAP3_REPO_URL` (remote) and `MIXTAP3_REF` (branch or tag).
See [ADVANCED.md](ADVANCED.md#bootstrap-environment-variables).

### Clean install from the live ISO

Boot the CachyOS live ISO, connect to the network and run the one-command
install. The bootstrap detects the live ISO and asks:

1. **Do a clean install of the operating system (CachyOS) first?** It
   runs [`os/cachyos-install.sh`](../os/cachyos-install.sh), the oarpy CachyOS
   installer of this repository (the copy next to the bootstrap when it runs
   from a checkout, otherwise the one at `MIXTAP3_REF`, downloaded: the same
   trust as the bootstrap itself: there is no pinned hash; a fork's
   `MIXTAP3_REPO_URL` on github.com makes it fetch the fork's script). It asks for confirmation, checks that the
   CachyOS mirrors are reachable and starts it. The network check retries for a
   few seconds, tries several mirrors and IPv4 alone, and when it fails it
   says why (DNS, timeout, TLS or the clock, no default route) instead of
   stopping at a generic error. Its reboot question is skipped so that Mixtap3
   can come next. `MIXTAP3_OS_SCRIPT_URL` runs another script instead (a gist
   page URL works). See [The CachyOS installer](#the-cachyos-installer) below.
2. **Install Mixtap3 into the new system now, without rebooting?** The
   bootstrap mounts the new system at `/mnt` (`MIXTAP3_TARGET_ROOT`) from the
   root partition the installer used and the system's own fstab (btrfs
   subvolumes and a separate `/home` included); with another OS script it asks
   for the root partition. It installs `sudo` there if it was left out.
   Mixtap3 is cloned into
   the new user's home and installed from inside `arch-chroot` as that user.
   A temporary sudoers rule lets it install packages without the new password
   and is removed when it finishes. Services, SDDM included, are enabled for
   the first boot.
3. **Reboot now?**

```bash
# Skip the first question and go straight to the CachyOS installer
bash -c "$(curl -fsSL https://raw.githubusercontent.com/oarpy/mixtap3/trunk/bootstrap.sh)" -- --os-install
```

Pass `--no-os-install` (or `MIXTAP3_OS_INSTALL=0`) to never be asked.

### The CachyOS installer

`os/cachyos-install.sh` is a single self-contained bash file (it also works
downloaded on its own: `sudo bash cachyos-install.sh`). Its interface is in
Spanish.

- **Main menu**, in the spirit of archinstall: it lists every section with its
  current value (disks and partitions, system and kernel, optional packages,
  language and time zone, users) and you enter them in any order. **Instalar**
  is only accepted when the plan is valid (a root partition, an EFI partition
  on UEFI, the GRUB disk on BIOS, a user); otherwise the missing pieces are
  listed. Partitioning is manual (`cfdisk`), so `/` can be on an NVMe and
  `/home` on an HDD. Every screen starts with a small oarpy logo, the installer
  name and a breadcrumb.
- **Interface**: [gum](https://github.com/charmbracelet/gum) when it is there;
  on the live ISO it tries to install it quietly (`pacman -Sy gum`, only with
  the network up and never in a dry run). Without gum it falls back to
  whiptail, then dialog. `OARPY_UI=gum|whiptail|dialog` forces one. It works on
  the Linux console (16 colours) and in graphical terminals (truecolor).
- **Install screen**: once you confirm, the command output goes to
  `/tmp/cachyos-tui-install.log` and the screen shows the oarpy avatar as
  half-block pixel art next to a big `OARPY` wordmark, a progress bar, the
  current step and the last log line. Logo and wordmark start dim and fill with
  colour from left to right as the install advances (truecolor, a 256-colour
  grayscale ramp or 16 colours depending on the terminal). It redraws when the
  window is resized and restores the terminal on exit, error or Ctrl-C. If the
  install fails it shows the last lines of the log and its path. It is skipped
  (plain output) on small terminals, `TERM=dumb`, `NO_COLOR`, without a TTY,
  with `OARPY_PLAIN=1`, `--plain`/`--verbose` and in `--dry-run`.
- `--dry-run` shows what would run without touching anything;
  `--splash-preview 500` draws one frame of the install screen at 50 %
  (`OARPY_COLS`, `OARPY_ROWS` and `OARPY_COLOR=truecolor|256|16|none` set the
  size and colours).

The bootstrap drives it through three environment variables, which you can use
too: `CACHYOS_NO_REBOOT=1` (do not offer a reboot, because Mixtap3 comes
next), `CACHYOS_ROOT_FILE=<path>` (write the root partition there when the
install finishes, so the bootstrap can mount it) and `CACHYOS_SKIP_NET_CHECK=1`
(the caller already checked the network).

#### Changing the logo

The logo is embedded in the script as grayscale levels (one hex digit per
pixel). Regenerate it from any image with the helper, which needs Pillow:

```bash
python3 -I os/tools/make-logo.py avatar.png --preview        # ASCII preview
python3 -I os/tools/make-logo.py avatar.png --crop 32,40,224,232 --size 32 \
  --patch os/cachyos-install.sh                              # rewrite the block
bash os/cachyos-install.sh --splash-preview 500              # see it
```

`--size` is the width and height in pixels (a multiple of 8; 32 gives 32
columns by 16 rows); `--crop left,top,right,bottom` picks the part of the image.

### What you see during the install

Once the questions are answered, the screen shows only the Mixtap3 logo
filling with colour, the current step and what is happening. Every command's
output goes to `~/.local/state/mixtap3/install.log`, warnings to
`~/install_errors.log`, and the summary at the end points to both when
something went wrong. Set `MIXTAP3_VERBOSE=1` to watch every command instead.

### From git

```bash
git clone https://github.com/oarpy/mixtap3.git ~/.mixtap3
cd ~/.mixtap3

# Install the CLI in ~/.cargo/bin (already in PATH with rustup)
cargo install --path cli --locked

mixtap3 install
```

With no options and an interactive terminal, the component selector opens
before anything is changed. This is the recommended way to install Mixtap3.

`mixtap3` finds the repository automatically from the path saved by
`bootstrap.sh`, and when it is in `~/.mixtap3` (or `~/.dotfiles`). For a clone
in another location, pass `--repo <path>` or set `MIXTAP3_REPO`.

If you prefer not to install the CLI, `./install.sh` remains a compatibility
entrypoint with the same selector, preferences and flags.

The first interactive install also asks whether to use `yay` or `paru` as the
AUR helper. The choice is saved in `~/.config/mixtap3/aur-helper` and is used
by the installer, the updater and the Package Manager. To change it later:

```bash
mixtap3 install --aur-helper paru
```

### From a package

The packages in [`packaging/aur`](../packaging/aur) install the CLI in
`/usr/bin` and the configuration source in `/usr/share/mixtap3`, which the CLI
searches by default. They are **not published on the AUR yet** (registrations
are closed), so build one from the repository:

```bash
git clone https://github.com/oarpy/mixtap3.git
cd mixtap3/packaging/aur/mixtap3-bin   # or mixtap3 / mixtap3-git
makepkg -si
mixtap3 install
```

`mixtap3-bin` needs no Rust toolchain; `mixtap3` and `mixtap3-git` build the
CLI. Once the packages are published, `yay -S mixtap3` (or `mixtap3-bin`,
`mixtap3-git`) does the same.

Update with `sudo pacman -Syu` (or `git pull` and `makepkg -si` for a local
build) and then `mixtap3 update` without `--pull`, because pacman owns the
source. If you previously installed with `bootstrap.sh`, remove
`~/.config/mixtap3/repo` first so the packaged copy is used. See
[AUR.md](AUR.md) for migration, uninstall and troubleshooting.

### Selector controls

| Key | Action |
| --- | --- |
| `Up` / `k` | Move up |
| `Down` / `j` | Move down |
| `Space` | Enable or disable the highlighted component |
| `a` | Enable every optional component |
| `n` | Disable every optional component |
| `/` | Search by id or description |
| `Esc` | Clear the search |
| `Enter` | Review the selection and continue |
| `q` | Cancel without changing anything |

Core components (`quickshell` and `hyprland`) are always enabled and cannot be
toggled. On wide terminals the selector shows a description panel next to the
list. `Enter` opens a review screen with the components that will be installed
and skipped in separate panels; preferences are saved only after you confirm.

In the review screen, use `j`/`k` or `PgUp`/`PgDn` to scroll, `Enter` or `y` to
start the installation, and `Esc` or `n` to go back. The installer and updater
also group the final summary by category and show the next steps as a numbered
list.

The `zsh` component includes the login shell change: selecting it sets zsh as
your default shell. If Starship is disabled, zsh falls back to a basic prompt.

## Change the selection later

With the CLI installed, use `mixtap3 components`:

```bash
mixtap3 components edit                 # interactive selector
mixtap3 components enable kitty         # save the preference
mixtap3 components disable kitty,nvim   # save the preference
mixtap3 components reset                # enable every optional component
```

Add `--apply` to save and run `mixtap3 update --no-input` in one step:

```bash
mixtap3 components edit --apply
```

Without `--apply`, run `mixtap3 update` when you want to deploy the new
selection. See [ADVANCED.md](ADVANCED.md#managing-components) for the full
command reference.

If you did not install the CLI, the compatibility entrypoint still works:

```bash
./install.sh --select
```

To disable or re-enable a specific component without opening the selector:

```bash
# Keep everything except Kitty and Neovim
./install.sh --exclude kitty,nvim

# Re-enable Kitty
./install.sh --include kitty
```

`--exclude` and `--include` persist the choice. For `--only`, `--dry-run`,
`--no-input`, `--no-packages` and the complete flag reference, see
[ADVANCED.md](ADVANCED.md).

## Preferences

`~/.config/mixtap3/preferences.conf` is a flat text file:

```text
# Mixtap3 preferences v1
# One disabled component id per line.

kitty
nvim
starship
```

A component that is not listed is enabled. Deleting the file restores the
default: every component is installed. Unknown ids are ignored at runtime and
reported as warnings by the installer.

The file is plain text on purpose. It can be read on a fresh Arch installation
before Python is installed, and it is easy to edit by hand.

## What a disabled component means

A disabled component is not:

- copied by `mixtap3 install` or `mixtap3 update`;
- installed or updated as a package;
- themed by `apply_theme.py`;
- updated by `apply_font.py`;
- changed by `apply_cursor.py`;
- reloaded or signalled after an update.

Disabling a component does **not** delete files that are already installed. It
only prevents Mixtap3 from touching them again. This makes exclusions safe:
you can try a component, disable it, and your previous files stay where they
are.

## Updating

With `mixtap3` in `PATH`, pull, rebuild and update in one step:

```bash
mixtap3 update --pull
```

`--pull` runs `git pull --ff-only` and then rebuilds and reinstalls the CLI
automatically. Use `--no-build` to skip the rebuild, or omit `--pull` if you
already pulled:

```bash
mixtap3 update
```

`mixtap3 update` reads the saved preferences and only copies, installs, themes
and reloads enabled components. It never reintroduces a component that was
excluded. It only opens the selector with `--select`; a normal update keeps the
saved selection.

To change the selection during an update:

```bash
mixtap3 update --select
mixtap3 update --exclude nvim
mixtap3 update --include kitty
```

`./update.sh` remains a compatibility entrypoint with the same flags and the
same native pipeline. For a dry run or automation, see
[ADVANCED.md](ADVANCED.md).

### Restoring a backup

The updater writes backups to `~/.mixtap3_backup/<timestamp>/`. To restore
the files it replaced:

```bash
backup=~/.mixtap3_backup/<timestamp>
[[ -d "$backup" ]] || backup=~/.dotfiles_backup/<timestamp>
cp -a "$backup/config/." ~/.config/
cp -a "$backup/home/." ~/
```

The second line keeps backups made by older versions restorable: they remain
in `~/.dotfiles_backup/<timestamp>/` and are not deleted.

To preview the SDDM theme without logging out:

```bash
sddm-greeter --test-mode --theme /usr/share/sddm/themes/mixtap3-sddm
```

## Compatibility with an existing setup

- Files that conflict with an enabled component are backed up to
  `~/.mixtap3_backup/<timestamp>/` before being replaced.
- Files that belong to disabled components are never read, copied or backed
  up by Mixtap3.
- Backups are written under `~/.mixtap3_backup/<timestamp>/`. Backups from
  older versions stay in `~/.dotfiles_backup/<timestamp>/` and are not deleted.
- `mixtap3 update` preserves `~/.config/zsh/zhistory` when the `zsh`
  component is enabled.

## Troubleshooting

**The selector does not appear.** It needs an interactive terminal. Run
`mixtap3 install --select` from a terminal. If the terminal is not
interactive, use `--exclude`/`--include` or see [ADVANCED.md](ADVANCED.md).

**A component I disabled is still themed.** Check that the preference file
contains the component id and re-run `mixtap3 update`. Files already written
by an older version are not deleted, but they are not updated again.

**A package I disabled was still installed.** It may be a dependency of an
enabled component. Mixtap3 only removes packages from its own explicit lists;
`pacman` still resolves dependencies.

**I want everything back.** Remove `~/.config/mixtap3/preferences.conf` and run
`mixtap3 update`.
