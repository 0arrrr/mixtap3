#!/usr/bin/env bash
#
# Mixtap3 bootstrap installer.
#
# Installs the build tools, clones Mixtap3, builds the `mixtap3` CLI into
# ~/.local/bin and starts `mixtap3 install`. It is safe to run again: an
# existing clone is updated with `git pull --ff-only`.
#
# It first offers a clean install of the operating system (CachyOS) with
# os/cachyos-install.sh of this repository (a hub-style TUI with the oarpy logo
# screen): the copy next to this script when it runs from a checkout, otherwise
# the one of the repository at MIXTAP3_REF, downloaded. Mixtap3 can then be
# installed into the new system straight from the live ISO, through arch-chroot,
# without a reboot in between.
#
# Usage:
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/oarpy/mixtap3/trunk/bootstrap.sh)"
#   bash bootstrap.sh --exclude kitty,nvim
#   bash bootstrap.sh --os-install          # clean CachyOS install first
#
# Environment:
#   MIXTAP3_DIR            Clone directory           (default: ~/.mixtap3)
#   MIXTAP3_BIN_DIR        CLI destination           (default: ~/.local/bin)
#   MIXTAP3_REPO_URL       Git remote                (default: GitHub)
#   MIXTAP3_REF            Branch or tag to install  (default: trunk)
#   MIXTAP3_OS_INSTALL     1 = clean OS install first, 0 = never ask
#   MIXTAP3_OS_SCRIPT_URL  Another OS install script instead of os/cachyos-install.sh
#                          (a gist URL or raw URL)
#   MIXTAP3_TARGET_ROOT    Where the new system is mounted (default: /mnt)
#   MIXTAP3_TARGET_USER    User of the new system to install Mixtap3 for
#
# Interface with the OS install script (set by this bootstrap; os/cachyos-install.sh
# reads them): CACHYOS_NO_REBOOT=1 (no reboot offer), CACHYOS_ROOT_FILE=<path>
# (it writes the new root partition there) and CACHYOS_SKIP_NET_CHECK=1 (the
# network was already checked here). A custom script without this interface is
# run through a small wrapper when it can be sourced, or as it is.

set -euo pipefail

REPO_URL="${MIXTAP3_REPO_URL:-https://github.com/oarpy/mixtap3.git}"
REF="${MIXTAP3_REF:-trunk}"
REPO_DIR="${MIXTAP3_DIR:-$HOME/.mixtap3}"
BIN_DIR="${MIXTAP3_BIN_DIR:-$HOME/.local/bin}"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/mixtap3"

# The CachyOS install script offered before Mixtap3 is os/cachyos-install.sh of
# this repository (same trust as this bootstrap): the copy next to this script
# when it runs from a checkout, otherwise it is downloaded from the repository
# at $REF. MIXTAP3_OS_SCRIPT_URL picks another script; a gist page URL works too
# and is turned into the raw URL of the gist's first file.
# The repository comes from MIXTAP3_REPO_URL when that is a github.com URL, so a
# fork installs its own script; otherwise oarpy/mixtap3. No pinned hash: the
# script is trusted like this bootstrap itself.
OS_RAW_REPO="oarpy/mixtap3"
case "$REPO_URL" in
  https://github.com/* | git@github.com:*)
    _repo="${REPO_URL#*github.com[/:]}"
    _repo="${_repo%/}"
    _repo="${_repo%.git}"
    [[ "$_repo" =~ ^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$ ]] && OS_RAW_REPO="$_repo"
    ;;
esac
DEFAULT_OS_SCRIPT_URL="https://raw.githubusercontent.com/$OS_RAW_REPO/$REF/os/cachyos-install.sh"
OS_SCRIPT_URL="${MIXTAP3_OS_SCRIPT_URL:-}"
# This file, when it runs from a file (empty for `bash -c "$(curl ...)"`).
SELF="${BASH_SOURCE[0]:-}"
TARGET_ROOT="${MIXTAP3_TARGET_ROOT:-/mnt}"
# Root partition of the new system, when the OS install script reports it.
OS_ROOT_DEVICE=""

info() { printf '[bootstrap] %s\n' "$*"; }
warn() { printf '[bootstrap] warning: %s\n' "$*" >&2; }
die() {
  printf '[bootstrap] error: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Usage: bash bootstrap.sh [--os-install | --no-os-install] [mixtap3 install options]

Optionally installs CachyOS from scratch first. Then clones Mixtap3 into
~/.mixtap3, builds the CLI into ~/.local/bin and runs `mixtap3 install` with
the remaining arguments.

Options:
  --os-install     Install the operating system (CachyOS) from scratch first
  --no-os-install  Do not ask about the operating system install

Environment:
  MIXTAP3_DIR            Clone directory           (default: ~/.mixtap3)
  MIXTAP3_BIN_DIR        CLI destination           (default: ~/.local/bin)
  MIXTAP3_REPO_URL       Git remote                (default: GitHub)
  MIXTAP3_REF            Branch or tag to install  (default: trunk)
  MIXTAP3_OS_INSTALL     1 = clean OS install first, 0 = never ask
  MIXTAP3_OS_SCRIPT_URL  Another OS install script instead of os/cachyos-install.sh
  MIXTAP3_TARGET_ROOT    Where the new system is mounted (default: /mnt)
  MIXTAP3_TARGET_USER    User of the new system to install Mixtap3 for

Examples:
  bash bootstrap.sh --exclude kitty,nvim
  bash bootstrap.sh --os-install
  MIXTAP3_REF=v2.3.0 bash bootstrap.sh
EOF
}

# ── questions ────────────────────────────────────────────────────────────────
# The questions read the terminal even when the script itself comes from a
# pipe (bash -c "$(curl ...)").
have_tty() { { : </dev/tty; } 2>/dev/null; }

# ask "question" y|n -> 0 for yes. Without a terminal the default is used.
ask() {
  local prompt="$1" default="$2" hint reply
  if [ "$default" = y ]; then hint="[Y/n]"; else hint="[y/N]"; fi
  if ! have_tty; then
    [ "$default" = y ]
    return
  fi
  printf '\033[1m%s\033[0m %s ' "$prompt" "$hint" >/dev/tty
  IFS= read -r reply </dev/tty || reply=""
  case "${reply,,}" in
    y | yes | s | si | sí) return 0 ;;
    n | no) return 1 ;;
    *) [ "$default" = y ] ;;
  esac
}

ask_value() {
  local prompt="$1" reply
  have_tty || return 1
  printf '\033[1m%s\033[0m ' "$prompt" >/dev/tty
  IFS= read -r reply </dev/tty || return 1
  printf '%s' "$reply"
}

# ── operating system install (CachyOS) ───────────────────────────────────────
is_live_iso() {
  [ -d /run/archiso ] && return 0
  grep -qE 'archisobasedir|archisolabel|cachyos' /proc/cmdline 2>/dev/null && return 0
  [ "$(id -un)" = liveuser ] && return 0
  return 1
}

as_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo "$@"
  fi
}

# gist.github.com/<user>/<id> -> gist.githubusercontent.com/<user>/<id>/raw
raw_script_url() {
  local url="${1%/}"
  case "$url" in
    https://gist.github.com/*/*)
      url="${url%%#*}"
      printf 'https://gist.githubusercontent.com/%s/raw\n' "${url#https://gist.github.com/}"
      ;;
    *) printf '%s\n' "$url" ;;
  esac
}

# ── network check ────────────────────────────────────────────────────────────
# Any HTTP answer proves the host is reachable: a CDN may answer a bare request
# with 403 or 404, which is not a network problem.
probe_host() {
  local code
  code="$(curl -sS -o /dev/null -L -r 0-0 --connect-timeout 10 --max-time 25 \
    -w '%{http_code}' "$@" 2>"$PROBE_ERR")" || true
  [ -n "$code" ] && [ "$code" != 000 ]
}

# Hosts the CachyOS install downloads from: the main mirror, the first mirror
# of the live ISO's mirror list and the Arch Linux geo mirror.
os_mirror_hosts() {
  local first=""
  printf '%s\n' mirror.cachyos.org
  if [ -f /etc/pacman.d/cachyos-mirrorlist ]; then
    first="$(sed -n 's|^[[:space:]]*Server[[:space:]]*=[[:space:]]*https\{0,1\}://\([^/]*\).*|\1|p' \
      /etc/pacman.d/cachyos-mirrorlist | head -n1)"
  fi
  [ -n "$first" ] && [ "$first" != mirror.cachyos.org ] && printf '%s\n' "$first"
  printf '%s\n' geo.mirror.pkgbuild.com
}

# Waits for the CachyOS mirrors to be reachable (up to three rounds) and, when
# they are not, says why: DNS, timeout, TLS (a wrong clock), or broken IPv6.
check_os_network() {
  local round host reached="" ipv4_only="" report=""
  local -a hosts
  mapfile -t hosts < <(os_mirror_hosts)
  PROBE_ERR="$(mktemp /tmp/mixtap3-net.XXXXXX)"
  info "Checking the network (CachyOS mirrors)..."
  for round in 1 2 3; do
    for host in "${hosts[@]}"; do
      if probe_host "https://$host/"; then
        reached="$host"
        break 2
      fi
      if probe_host -4 "https://$host/"; then
        reached="$host"
        ipv4_only=1
        break 2
      fi
    done
    [ "$round" -lt 3 ] && sleep $((round * 3))
  done

  if [ -n "$reached" ]; then
    rm -f "$PROBE_ERR"
    if [ -n "$ipv4_only" ]; then
      warn "$reached only answers over IPv4: IPv6 looks broken on this network."
      warn "If downloads stall, turn IPv6 off: nmcli connection modify <name> ipv6.method disabled"
    fi
    info "Network OK ($reached)."
    return 0
  fi

  for host in "${hosts[@]}"; do
    probe_host "https://$host/" || true
    report+="    $host: $(head -c 200 "$PROBE_ERR" | tr '\n' ' ')"$'\n'
    if ! getent hosts "$host" >/dev/null 2>&1; then
      report+="      (the name does not resolve: DNS problem)"$'\n'
    fi
  done
  rm -f "$PROBE_ERR"
  printf '[bootstrap] error: the CachyOS mirrors cannot be reached:\n%s' "$report" >&2
  printf '[bootstrap] date on this machine: %s (a wrong clock breaks TLS)\n' "$(date -u)" >&2
  if command -v ip >/dev/null 2>&1; then
    printf '[bootstrap] network interfaces:\n' >&2
    ip -brief address 2>/dev/null | sed 's/^/    /' >&2
    ip route show default 2>/dev/null | grep -q . ||
      printf '    (there is no default route: not connected)\n' >&2
  fi
  die "connect to the network (nmcli device wifi connect <ssid> --ask, or iwctl) and run the bootstrap again"
}

# Which OS install script to use: "local <path>" for the one of this checkout,
# "url <url>" for a script to download (the custom MIXTAP3_OS_SCRIPT_URL, or the
# repository's at $REF when this bootstrap does not run from a checkout).
os_script_choice() {
  local dir
  if [ -n "$OS_SCRIPT_URL" ]; then
    printf 'url %s\n' "$(raw_script_url "$OS_SCRIPT_URL")"
    return 0
  fi
  if [ -n "$SELF" ] && [ -f "$SELF" ]; then
    dir="$(cd "$(dirname "$SELF")" && pwd)"
    if [ -f "$dir/os/cachyos-install.sh" ]; then
      printf 'local %s\n' "$dir/os/cachyos-install.sh"
      return 0
    fi
  fi
  printf 'url %s\n' "$DEFAULT_OS_SCRIPT_URL"
}

# Does the script speak the CACHYOS_* interface (see the top of this file)?
os_script_has_interface() {
  grep -q 'CACHYOS_ROOT_FILE' "$1" && grep -q 'CACHYOS_NO_REBOOT' "$1"
}

# Can a custom OS install script be chained to this bootstrap? The older CachyOS
# TUI installer can be sourced without running (its main is guarded), which lets
# its own reboot be skipped and its root partition be read back.
os_script_chains() {
  # shellcheck disable=SC2016 # the line is matched literally
  grep -qF 'if [[ ${BASH_SOURCE[0]} == "$0" ]]; then main "$@"; fi' "$1" &&
    grep -q '^root_dev()' "$1" && grep -q '^ui_yesno()' "$1" && grep -q '^ui_msg()' "$1"
}

# Only for custom scripts without the CACHYOS_* interface: runs the script with
# its reboot skipped and, when it finishes, writes its root partition to a file
# (a function override that catches its final dialog), so Mixtap3 can be
# installed before the reboot. Everything else is the script as it is.
write_os_runner() {
  cat >"$1" <<'RUNNER'
script=$1
root_file=$2
shift 2
# shellcheck source=/dev/null
source "$script"
reboot() { :; }
curl() {
  if [[ " $* " == *" -fsI "*"://mirror.cachyos.org "* ]]; then
    return 0
  fi
  command curl "$@"
}
eval "$(declare -f ui_yesno | sed '1s/^ui_yesno/os_ui_yesno/')"
ui_yesno() {
  if [[ $1 == "Instalación completa" ]]; then
    root_dev >"$root_file"
    ui_msg "$1" "CachyOS quedó instalado.\n\nAhora sigue Mixtap3: se puede instalar en el sistema nuevo sin reiniciar."
    return 1
  fi
  os_ui_yesno "$@"
}
main "$@"
RUNNER
}

# Run a command as root, reading the terminal even when the bootstrap itself
# comes from a pipe.
run_as_root_on_tty() {
  if have_tty; then
    as_root "$@" </dev/tty
  else
    as_root "$@"
  fi
}

run_os_install() {
  local kind location dir script runner root_file sum var
  local -a envs
  dir="$(mktemp -d /tmp/mixtap3-os.XXXXXX)"
  root_file="$dir/root-device"
  read -r kind location < <(os_script_choice)
  if [ "$kind" = local ]; then
    script="$location"
    info "Using the CachyOS installer of this checkout: $script"
  else
    command -v curl >/dev/null 2>&1 || die "curl is needed to download the OS install script"
    script="$dir/install-os.sh"
    info "Downloading the OS install script from $location..."
    curl -fsSL --retry 3 -o "$script" "$location" || die "could not download $location"
    sum="$(sha256sum "$script" | cut -d' ' -f1)"
    info "Script SHA-256: $sum"
  fi
  bash -n "$script" || die "the OS install script is not a valid bash script"
  ask "Run the CachyOS install script now? It can erase the disk you choose in it." y ||
    die "OS install cancelled"
  check_os_network

  info "Starting the CachyOS install script..."
  if os_script_has_interface "$script"; then
    envs=(CACHYOS_NO_REBOOT=1 "CACHYOS_ROOT_FILE=$root_file" CACHYOS_SKIP_NET_CHECK=1)
    for var in COLORTERM NO_COLOR OARPY_UI OARPY_PLAIN OARPY_COLOR; do
      [ -n "${!var:-}" ] && envs+=("$var=${!var}")
    done
    run_as_root_on_tty env "${envs[@]}" bash "$script" || die "the OS install script failed"
    # It exits successfully when cancelled too; only a finished install
    # reports its root partition.
    OS_ROOT_DEVICE="$(cat "$root_file" 2>/dev/null || true)"
    [ -n "$OS_ROOT_DEVICE" ] || die "the operating system was not installed"
  elif os_script_chains "$script"; then
    runner="$dir/run-os.sh"
    write_os_runner "$runner"
    run_as_root_on_tty bash "$runner" "$script" "$root_file" || die "the OS install script failed"
    OS_ROOT_DEVICE="$(cat "$root_file" 2>/dev/null || true)"
    [ -n "$OS_ROOT_DEVICE" ] || die "the operating system was not installed"
  else
    run_as_root_on_tty bash "$script" || die "the OS install script failed"
  fi
  rm -rf "$dir"
  info "Operating system installed."
}

target_ready() {
  [ -x "$TARGET_ROOT/usr/bin/pacman" ] && [ -f "$TARGET_ROOT/etc/os-release" ]
}

# Mount the new system when the OS script left it unmounted: its root
# partition, then everything in its fstab (btrfs subvolumes, /home, /boot...).
mount_target() {
  local device="$OS_ROOT_DEVICE" fstype
  target_ready && return 0
  if [ -z "$device" ]; then
    info "The new system is not mounted at $TARGET_ROOT."
    have_tty && lsblk -o NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS >/dev/tty 2>/dev/null
    device="$(ask_value "Root partition of the new system (for example /dev/nvme0n1p2):")" ||
      return 1
  fi
  info "Mounting the new system ($device) at $TARGET_ROOT..."
  if [ ! -b "$device" ]; then
    warn "$device is not a block device"
    return 1
  fi
  as_root mkdir -p "$TARGET_ROOT"
  fstype="$(lsblk -no FSTYPE "$device" 2>/dev/null | head -n1)"
  if [ "$fstype" = btrfs ]; then
    as_root mount -o subvol=@ "$device" "$TARGET_ROOT" 2>/dev/null ||
      as_root mount "$device" "$TARGET_ROOT" || return 1
  else
    as_root mount "$device" "$TARGET_ROOT" || return 1
  fi
  if [ -f "$TARGET_ROOT/etc/fstab" ]; then
    as_root mount --all --fstab "$TARGET_ROOT/etc/fstab" --target-prefix "$TARGET_ROOT" ||
      warn "some filesystems of the new system could not be mounted"
  fi
  target_ready
}

target_user() {
  local -a users
  if [ -n "${MIXTAP3_TARGET_USER:-}" ]; then
    printf '%s\n' "$MIXTAP3_TARGET_USER"
    return 0
  fi
  mapfile -t users < <(awk -F: '$3 >= 1000 && $3 < 60000 && $6 ~ /^\/home\// { print $1 }' \
    "$TARGET_ROOT/etc/passwd")
  case "${#users[@]}" in
    0) return 1 ;;
    1) printf '%s\n' "${users[0]}" ;;
    *)
      have_tty && printf 'Users in the new system: %s\n' "${users[*]}" >/dev/tty
      ask_value "Install Mixtap3 for which user?"
      ;;
  esac
}

# Install Mixtap3 into the freshly installed system from the live ISO. The
# repository is cloned into the new user's home and this bootstrap runs again
# inside arch-chroot as that user. A temporary sudoers rule lets it install
# packages without the new password; it is removed when the chroot ends.
install_into_target() {
  local user uid gid home rule clone
  mount_target || die "the new system is not mounted; reboot into it and run the bootstrap there"
  user="$(target_user)" || die "no regular user found in the new system"
  [ -n "$user" ] || die "no user selected"
  uid="$(awk -F: -v u="$user" '$1 == u { print $3 }' "$TARGET_ROOT/etc/passwd")"
  gid="$(awk -F: -v u="$user" '$1 == u { print $4 }' "$TARGET_ROOT/etc/passwd")"
  home="$(awk -F: -v u="$user" '$1 == u { print $6 }' "$TARGET_ROOT/etc/passwd")"
  if [ -z "$uid" ] || [ -z "$home" ]; then
    die "user $user does not exist in the new system"
  fi

  command -v arch-chroot >/dev/null 2>&1 ||
    as_root pacman -Sy --needed --noconfirm arch-install-scripts ||
    die "arch-chroot is not available"
  command -v git >/dev/null 2>&1 ||
    as_root pacman -Sy --needed --noconfirm git ||
    die "git is not available"

  # The install inside the chroot needs sudo, which the OS script may leave out.
  if [ ! -x "$TARGET_ROOT/usr/bin/sudo" ]; then
    info "Installing sudo in the new system..."
    as_root arch-chroot "$TARGET_ROOT" pacman -S --needed --noconfirm sudo ||
      die "sudo could not be installed in the new system"
  fi

  clone="$TARGET_ROOT$home/.mixtap3"
  if [ ! -d "$clone/.git" ]; then
    info "Cloning Mixtap3 ($REF) into $home/.mixtap3 of the new system..."
    as_root git clone --depth 1 --branch "$REF" --single-branch "$REPO_URL" "$clone" ||
      die "could not clone $REPO_URL"
  fi
  as_root chown -R "$uid:$gid" "$clone"

  rule="$TARGET_ROOT/etc/sudoers.d/99-mixtap3-install"
  printf '%s ALL=(ALL:ALL) NOPASSWD: ALL\n' "$user" | as_root tee "$rule" >/dev/null
  as_root chmod 0440 "$rule"
  # The rule must never outlive the installation, even when it fails.
  # shellcheck disable=SC2064
  trap "as_root rm -f '$rule'" EXIT

  info "Installing Mixtap3 for $user inside the new system (arch-chroot)..."
  local tty_in=/dev/null
  have_tty && tty_in=/dev/tty
  as_root arch-chroot "$TARGET_ROOT" runuser -u "$user" -- env -i \
    HOME="$home" USER="$user" LOGNAME="$user" SHELL=/bin/bash \
    PATH="/usr/local/sbin:/usr/local/bin:/usr/bin" \
    TERM="${TERM:-linux}" COLORTERM="${COLORTERM:-}" LANG="${LANG:-C.UTF-8}" \
    MIXTAP3_CHROOT=1 MIXTAP3_REF="$REF" MIXTAP3_REPO_URL="$REPO_URL" \
    bash "$home/.mixtap3/bootstrap.sh" --no-os-install "$@" <"$tty_in" ||
    warn "the Mixtap3 installation inside the new system reported an error"

  as_root rm -f "$rule"
  trap - EXIT
  info "Mixtap3 is installed in the new system."
}

os_install_flow() {
  run_os_install
  if ask "Install Mixtap3 into the new system now, straight from the ISO, without rebooting?" y; then
    install_into_target "$@"
  else
    info "After rebooting into the new system, run the Mixtap3 bootstrap again."
  fi
  sync
  if ask "Reboot now?" y; then
    as_root reboot
  fi
  exit 0
}

# Sourced from a file (the tests do it): stop after the definitions.
if [ -n "$SELF" ] && [ "$SELF" != "$0" ]; then
  return 0
fi

# ── arguments ────────────────────────────────────────────────────────────────
os_install="${MIXTAP3_OS_INSTALL:-}"
args=()
for arg in "$@"; do
  case "$arg" in
    -h | --help)
      usage
      exit 0
      ;;
    --os-install) os_install=1 ;;
    --no-os-install) os_install=0 ;;
    *) args+=("$arg") ;;
  esac
done
set -- "${args[@]+"${args[@]}"}"

command -v pacman >/dev/null 2>&1 ||
  die "Mixtap3 only supports Arch Linux and Arch-based distributions (pacman not found)"

# Inside the chroot of a new system the OS is already installed.
if [ -n "${MIXTAP3_CHROOT:-}" ]; then
  os_install=0
fi

if [ -z "$os_install" ] && have_tty; then
  if is_live_iso; then
    printf '\nLive ISO detected.\n' >/dev/tty
    if ask "Do a clean install of the operating system (CachyOS) before Mixtap3?" y; then
      os_install=1
    fi
  elif ask "Do a clean install of the operating system (CachyOS) first? (only from the live ISO)" n; then
    os_install=1
  fi
fi

if [ "${os_install:-0}" = 1 ]; then
  os_install_flow "$@"
fi

[ "$(id -u)" -eq 0 ] && die "run the bootstrap as your normal user, not as root"

# Prefer a rustup toolchain when it is installed but not in PATH.
if [ -d "$HOME/.cargo/bin" ]; then
  case ":$PATH:" in
    *":$HOME/.cargo/bin:"*) ;;
    *) PATH="$HOME/.cargo/bin:$PATH" ;;
  esac
fi

missing=()
command -v git >/dev/null 2>&1 || missing+=(git)
{ command -v cc >/dev/null 2>&1 && command -v make >/dev/null 2>&1; } ||
  missing+=(base-devel)
if ! command -v cargo >/dev/null 2>&1 || ! command -v rustc >/dev/null 2>&1; then
  if command -v rustup >/dev/null 2>&1; then
    info "Installing the stable Rust toolchain with rustup..."
    rustup toolchain install stable --profile minimal
  elif pacman -Q rustup >/dev/null 2>&1; then
    die "rustup is installed but not in PATH; add its bin directory to PATH and retry"
  else
    missing+=(rust)
  fi
fi

if ((${#missing[@]})); then
  info "Installing build dependencies: ${missing[*]}"
  sudo -v || die "sudo authentication failed"
  sudo pacman -S --needed --noconfirm "${missing[@]}" ||
    die "could not install the build dependencies"
fi

# rustup may have created ~/.cargo/bin after the first PATH check.
if [ -d "$HOME/.cargo/bin" ]; then
  case ":$PATH:" in
    *":$HOME/.cargo/bin:"*) ;;
    *) PATH="$HOME/.cargo/bin:$PATH" ;;
  esac
fi

command -v cargo >/dev/null 2>&1 || die "cargo is still not available in PATH"

# ── repository ───────────────────────────────────────────────────────────────
if [ -d "$REPO_DIR/.git" ]; then
  if git -C "$REPO_DIR" symbolic-ref -q HEAD >/dev/null 2>&1; then
    info "Updating the existing clone at $REPO_DIR..."
    git -C "$REPO_DIR" pull --ff-only ||
      die "could not update $REPO_DIR; commit or stash your local changes and retry"
  else
    info "Checking out $REF in the existing clone at $REPO_DIR..."
    git -C "$REPO_DIR" fetch --depth 1 origin "$REF" &&
      git -C "$REPO_DIR" checkout -q "$REF" ||
      die "could not check out $REF in $REPO_DIR"
  fi
elif [ -e "$REPO_DIR" ]; then
  die "$REPO_DIR exists but is not a git checkout; move it away and retry"
else
  info "Cloning Mixtap3 ($REF) into $REPO_DIR..."
  git clone --depth 1 --branch "$REF" --single-branch "$REPO_URL" "$REPO_DIR" ||
    die "could not clone $REPO_URL"
fi

[ -f "$REPO_DIR/config/quickshell/components.tsv" ] ||
  die "$REPO_DIR does not look like the Mixtap3 repository"

# Store an absolute path in the marker, even when MIXTAP3_DIR is relative.
REPO_DIR="$(cd "$REPO_DIR" && pwd)"

# ── build and install the CLI ────────────────────────────────────────────────
info "Building the mixtap3 CLI (the first build downloads the Rust dependencies)..."
(cd "$REPO_DIR" && cargo build --release --locked) ||
  die "could not build the mixtap3 CLI"

target_dir="${CARGO_TARGET_DIR:-$REPO_DIR/target}"
if [[ "$target_dir" != /* ]]; then
  target_dir="$REPO_DIR/$target_dir"
fi
built="$target_dir/release/mixtap3"
[ -x "$built" ] || die "the build finished but $built is missing"

info "Installing the CLI in $BIN_DIR/mixtap3..."
mkdir -p "$BIN_DIR"
install -Dm755 "$built" "$BIN_DIR/mixtap3" ||
  die "could not install the mixtap3 CLI in $BIN_DIR"

# Remember the repository so the CLI finds it from any directory.
mkdir -p "$CONFIG_DIR"
printf '%s\n' "$REPO_DIR" >"$CONFIG_DIR/repo"

path_had_bin=0
case ":$PATH:" in
  *":$BIN_DIR:"*) path_had_bin=1 ;;
  *) export PATH="$BIN_DIR:$PATH" ;;
esac

if ((path_had_bin == 0)); then
  info "$BIN_DIR is not in PATH for this session; Mixtap3's zsh configuration will add it after installation."
fi

# ── run the installer ────────────────────────────────────────────────────────
info "Starting the Mixtap3 installer..."
if [ -t 0 ]; then
  exec "$BIN_DIR/mixtap3" install "$@"
elif [ -r /dev/tty ]; then
  exec "$BIN_DIR/mixtap3" install "$@" </dev/tty
else
  warn "no terminal attached; using the saved component preferences"
  exec "$BIN_DIR/mixtap3" install --no-input "$@"
fi
