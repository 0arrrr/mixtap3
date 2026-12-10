# Advanced installation and automation

This guide covers non-interactive flags, dry runs and automation. For a normal
installation, use the selector described in [INSTALL.md](INSTALL.md).

`mixtap3` is the canonical command. `./install.sh` and `./update.sh` remain
compatibility entrypoints with the same selector, preferences and flags:
`./install.sh <flags>` is equivalent to `mixtap3 install <flags>`, and
`./update.sh <flags>` is equivalent to `mixtap3 update <flags>`.

## Flag reference

| Flag | Effect |
| --- | --- |
| `--exclude IDS` | Disable the listed components and save the preference. |
| `--only IDS` | Enable only the listed optional components (core is always on). |
| `--include IDS` | Re-enable the listed components. |
| `--select` | Open the interactive selector. |
| `--no-input` | Never prompt; use the saved preferences. |
| `--aur-helper NAME` | Use `yay` or `paru` as the AUR helper and save the choice. |
| `--dry-run` | Print every action without writing files or running package changes. |
| `--no-packages` | Skip `pacman` and the AUR helper; useful for configuration-only installs. |
| `--pull` | Update only: run `git pull --ff-only` before updating (requires a git checkout). |
| `--no-pull` | Update only: do not pull the source. This is the default; conflicts with `--pull`. |
| `--no-build` | Update only: do not rebuild the CLI after `--pull`. |
| `--help` | Show the built-in help. |

`--no-build` only applies when `--pull` is also given. `--pull` and
`--no-pull` are mutually exclusive; `--no-pull` is the default.

### install vs update

| | `mixtap3 install` | `mixtap3 update` |
| --- | --- | --- |
| Purpose | First deployment or full reapply | Refresh an existing installation |
| Interactive selector | Opens by default | Only with `--select` |
| Selection flags | Persist to preferences | Persist to preferences |
| `--pull` / `--no-build` | Not available | Available |
| Requires an existing install | No | Yes (`~/.config/quickshell`) |

Both commands apply the saved preferences. By default, `install` opens the
selector and `update` does not; use `--select` to review the selection in
either command.

Lists are comma-separated. Flags can be combined and repeated:

```bash
mixtap3 install --exclude kitty --exclude nvim --no-input
mixtap3 install --exclude=kitty,nvim --dry-run
```

`--exclude` and `--only` persist the selection. `--include` removes ids from
the disabled list. If both `--only` and `--exclude` are given, `--exclude` is
applied last and wins.

Selection flags make the run non-interactive. Add `--select` if you want to
review the resulting selection in the selector before continuing.

## Examples

```bash
# Disable a few applications and keep everything else
mixtap3 install --exclude kitty,nvim,starship

# Install only the core shell plus Kitty and Zsh
mixtap3 install --only quickshell,hyprland,kitty,zsh

# Re-enable components that were disabled before
mixtap3 install --include kitty

# Use the saved preferences, never prompt
mixtap3 install --no-input

# Show the full plan without changing the system
mixtap3 install --dry-run

# Install configuration only; do not touch packages
mixtap3 install --no-packages

# Use paru for the AUR and save the choice
mixtap3 install --aur-helper paru
```

## Dry run

`--dry-run` writes preferences to a temporary file, prints every copy, backup,
package and reload action, and exits without changing the system. It is the
recommended way to check a selection before applying it:

```bash
mixtap3 install --dry-run --only quickshell,hyprland,kitty,zsh
mixtap3 update --dry-run --exclude nvim
```

It is also useful when reporting an installation problem:

```bash
mixtap3 install --dry-run --no-input --no-packages
```

The output shows which components would be copied, which packages would be
installed and which reload commands would run.

## Configuration only

`--no-packages` skips all package operations. This is useful when the packages
are already installed or managed by another tool.

The `zsh` component also sets zsh as the login shell. If zsh is missing (for
example when using `--no-packages`), the installer prints a warning and skips
the login shell change instead of failing. The same applies to a missing
`yay`: AUR packages are skipped with a warning.

## Managing components

`mixtap3 components` edits the saved selection without running the installer.
It only writes `~/.config/mixtap3/preferences.conf`; it never copies, installs
or deletes files.

```bash
mixtap3 components list                 # status, id, label
mixtap3 components list --enabled       # only enabled components
mixtap3 components list --disabled      # only disabled components
mixtap3 components list --json          # machine-readable report
mixtap3 components enable kitty         # save the preference
mixtap3 components disable kitty,nvim   # save the preference
mixtap3 components edit                 # interactive selector
mixtap3 components reset                # enable every optional component
```

`enable` and `disable` are additive: they change only the ids you pass.
`reset` clears the disabled list. Core components (`quickshell` and
`hyprland`) cannot be disabled, and unknown ids are rejected.

To save the selection and apply it in one step, add `--apply`:

```bash
mixtap3 components enable kitty --apply
mixtap3 components disable obsidian --apply
mixtap3 components edit --apply
```

`--apply` runs `mixtap3 update --no-input` after saving, so it requires an
existing installation (`~/.config/quickshell`). Without `--apply`, run
`mixtap3 update` yourself when you want to deploy the new selection.

Disabling a component keeps files that are already installed; it only stops
Mixtap3 from touching them again. Enabling a component does not deploy it
until the next `install` or `update`.

## Automation recipes

```bash
# Fresh install with the saved preferences, no prompts
mixtap3 install --no-input

# Update without touching packages or asking questions
mixtap3 update --no-input --no-packages

# Preview an update in CI or a support session
mixtap3 update --dry-run --no-input

# Disable a component for an unattended install
mixtap3 install --exclude obsidian --no-input
```

## Bootstrap environment variables

`bootstrap.sh` installs the build tools, clones the repository and installs the
CLI before running `mixtap3 install`. These variables override its defaults:

| Variable | Effect |
| --- | --- |
| `MIXTAP3_DIR` | Clone directory. Default: `~/.mixtap3`. |
| `MIXTAP3_BIN_DIR` | CLI destination. Default: `~/.local/bin`. |
| `MIXTAP3_REPO_URL` | Git remote. Default: the GitHub repository. |
| `MIXTAP3_REF` | Branch or tag to install. Default: `trunk`. |
| `MIXTAP3_OS_INSTALL` | `1` runs the clean OS (CachyOS) install first, `0` never asks. Same as `--os-install` / `--no-os-install`. |
| `MIXTAP3_OS_SCRIPT_URL` | Another OS install script instead of the repository's `os/cachyos-install.sh`: a gist page URL or a raw URL. A script without the `CACHYOS_*` interface (see [INSTALL.md](INSTALL.md#the-cachyos-installer)) is sourced through a small wrapper when it can be, or run as it is. |
| `MIXTAP3_TARGET_ROOT` | Where the new system is mounted after the OS install. Default: `/mnt`. |
| `MIXTAP3_TARGET_USER` | User of the new system to install Mixtap3 for. Default: the only regular user, or asked. |

These variables apply to `mixtap3 install` and `install.sh` themselves:

| Variable | Effect |
| --- | --- |
| `MIXTAP3_PLAIN` | Set to any value to turn off the logo screen during `mixtap3 install` and `update` and keep the plain log. |
| `MIXTAP3_VERBOSE` | Set to `1` to show every command's output instead of the logo screen. |
| `MIXTAP3_CHROOT` | Set by the bootstrap when installing into a new system from the live ISO: services are enabled for the first boot instead of started. |
| `MIXTAP3_NO_WALLPAPERS` | Set to `1` to skip preloading `~/Pictures/Wallpapers`. |
| `MIXTAP3_WALLPAPERS_URL` | Base URL holding `wallpapers.tar.gz` and `SHA256SUMS`. Default: the latest `ilyamiro/shell-wallpapers` release. |

```bash
# Pin a release and install the CLI in a custom directory
MIXTAP3_REF=v2.3.0 MIXTAP3_BIN_DIR="$HOME/bin" bash bootstrap.sh
```

The script keeps the terminal attached so the selector works. Without a
terminal it falls back to `--no-input` and the saved preferences.

## Editing preferences directly

`mixtap3 components` is the supported way to change the selection. If the CLI
is not installed, the Python helper reads and writes the same file:

```bash
python config/quickshell/Scripts/mixtap3_components.py list
python config/quickshell/Scripts/mixtap3_components.py disable obsidian
python config/quickshell/Scripts/mixtap3_components.py enable obsidian
python config/quickshell/Scripts/mixtap3_components.py validate
```

See [COMPONENTS.md](COMPONENTS.md) for the manifest and the exact file format.

## Flag troubleshooting

**A flag is not recognized.** Run `mixtap3 install --help` or
`mixtap3 update --help` and check the spelling. Unknown options stop the
command before any change is made.

**`--select` does nothing.** It needs an interactive terminal. Without one, the
saved preferences are used.

**`--no-input` installed something I did not expect.** Check
`~/.config/mixtap3/preferences.conf` and run
`mixtap3 install --dry-run --no-input` to see the resulting plan.
