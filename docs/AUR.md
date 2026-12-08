# Installing Mixtap3 from a package

> [!IMPORTANT]
> The packages are ready in [`packaging/aur`](../packaging/aur) but **not
> published on the AUR yet**: AUR registrations are currently closed. Until they
> open, build the package from this repository with `makepkg` (see
> [Install without the AUR](#install-without-the-aur)). The `yay -S` commands
> will work once the packages are published.

The packages install the `mixtap3` CLI and the configuration source under
`/usr/share/mixtap3`. The installer then copies the selected components into
your home directory, exactly like the bootstrap and git workflows.

| Package | Build | Best for |
| --- | --- | --- |
| `mixtap3` | Compiles the CLI from the release source | Normal installs |
| `mixtap3-bin` | Downloads the prebuilt static binary | Machines without a Rust toolchain |
| `mixtap3-git` | Tracks `trunk` | Testing unreleased changes |

All three provide `mixtap3` and conflict with each other.

## Install without the AUR

The PKGBUILDs download the release assets from GitHub, so they work before the
packages are published:

```bash
git clone https://github.com/oarpy/mixtap3.git
cd mixtap3/packaging/aur/mixtap3-bin   # or mixtap3 / mixtap3-git
makepkg -si
```

`makepkg -si` needs `base-devel`. `mixtap3-bin` does not need Rust;
`mixtap3` and `mixtap3-git` build the CLI and need the `rust` package.

Then deploy the desktop configuration as your normal user:

```bash
mixtap3 install
```

## Install from the AUR

Once the packages are published:

```bash
yay -S mixtap3       # builds the CLI from source
# or
yay -S mixtap3-bin   # prebuilt binary, no Rust toolchain needed
# or
yay -S mixtap3-git   # tracks trunk
```

The component selector works the same as in the bootstrap installer. Reboot
after the first installation so services, themes and shell changes take effect.

## Update

The source is managed by pacman, so update it with your package manager and
then apply the new configuration:

```bash
sudo pacman -Syu
mixtap3 update
```

If you built the package locally, update the clone and rebuild first:

```bash
cd mixtap3
git pull --ff-only
cd packaging/aur/mixtap3-bin
makepkg -si
mixtap3 update
```

Do **not** pass `--pull`. That flag runs `git pull` and rebuilds the CLI, which
does not apply to a package-managed copy. `mixtap3 update` without `--pull`
uses the source already installed in `/usr/share/mixtap3`.

## Migrating from bootstrap or a git clone

`mixtap3` looks for the repository in several places. A path saved by
`bootstrap.sh` in `~/.config/mixtap3/repo` takes priority over
`/usr/share/mixtap3`, so remove the marker when switching to a package:

```bash
rm -f ~/.config/mixtap3/repo
```

You can keep the old clone for reference, but the package copy is the one that
will be updated by pacman. If you want to be explicit, pass the packaged path:

```bash
mixtap3 doctor --repo /usr/share/mixtap3
mixtap3 install --repo /usr/share/mixtap3
```

## Uninstall

```bash
sudo pacman -Rns mixtap3
```

Use the name you installed (`mixtap3`, `mixtap3-bin` or `mixtap3-git`). This
removes the CLI and `/usr/share/mixtap3`. Your deployed configuration in
`~/.config`, your backups in `~/.mixtap3_backup` and the SDDM theme are left
untouched.

## Troubleshooting

- `mixtap3: command not found`: make sure `/usr/bin` is in `PATH`.
- `makepkg: command not found`: install `base-devel`.
- `==> ERROR: Missing dependencies` (`-> rust`) while building `mixtap3` or
  `mixtap3-git`: install the `rust` package, or use `mixtap3-bin`, which needs
  no toolchain.
- `could not locate the Mixtap3 repository`: remove a stale
  `~/.config/mixtap3/repo` marker or pass `--repo /usr/share/mixtap3`.
- `not a git checkout`: you passed `--pull` to a package-managed install. Use
  `sudo pacman -Syu` (or rebuild the local package) and then `mixtap3 update`.
- `mixtap3 doctor` reports a version mismatch: update the package and run
  `mixtap3 update` so the configuration matches the binary.
