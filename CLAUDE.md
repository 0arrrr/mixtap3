# Mixtap3 — guide for AI agents

Mixtap3 is a Hyprland + Quickshell desktop for Arch Linux and CachyOS, with
its own installer and updater (the `mixtap3` Rust CLI).

## Map

| Path | What |
| --- | --- |
| `bootstrap.sh` | One-command installer: optional CachyOS clean install, install from the live ISO via arch-chroot, builds the CLI and runs `mixtap3 install` |
| `cli/src/` | Rust CLI: `install.rs`, `update.rs`, `ai.rs` (Engram + agent kit), `cassette.rs` (logo screen), `selector.rs` (TUI), `manifest.rs`/`prefs.rs` (components) |
| `config/quickshell/` | QML shell, services, modules, Python helper scripts, `components.tsv` |
| `config/hypr/` | Hyprland config in Lua |
| `config/*` | Other dotfiles deployed to `~/.config` (kitty, nvim, starship, ...) |
| `packages.txt`, `packages-aur.txt` | Package lists (filtered by disabled components) |
| `install.sh`, `update.sh`, `lib/*.sh` | Bash compatibility entry points |
| `.claude/agents`, `.claude/skills`, `ai/instructions.md` | AI agent kit, also deployed to users who pick an AI agent |
| `tests/` | Python tests (components, appliers, shell scripts, version sync) |
| `docs/` | User documentation |

## Skills

Load the matching skill before changing an area:
`mixtap3-installer`, `mixtap3-components`, `mixtap3-quickshell`,
`mixtap3-theming`, `mixtap3-hyprland`, `mixtap3-release`,
`mixtap3-troubleshooting`, `mixtap3-memory`, `mixtap3-orchestration`.

## Agents

The project runs the main session as `mixtap3-orchestrator` (Opus), which
plans and delegates: `mixtap3-architect` (Opus) for hard analysis,
`mixtap3-coder` (Sonnet) to write code, `mixtap3-reviewer` (Sonnet) to review,
`mixtap3-scout` and `mixtap3-runner` (Haiku) for lookups and commands.

## Checks (run as a normal user; the CLI refuses to run as root)

```bash
cargo fmt --all -- --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
python -m unittest discover -s tests -v
python config/quickshell/Scripts/mixtap3_components.py validate --repo-root .
bash -n bootstrap.sh install.sh update.sh lib/*.sh
shellcheck --severity=error bootstrap.sh install.sh update.sh lib/*.sh
```

## Conventions

- The component format (`components.tsv`, preferences) has three readers —
  Rust, Python and bash — and they must stay in sync.
- Installer steps warn and continue on optional failures, honour `--dry-run`
  and never prompt once the logo screen is up.
- External commands take argument arrays; never interpolate user data into
  shell strings (QML `Process`, Python `subprocess`, Rust `Command`).
- Keep the version equal in `cli/Cargo.toml`, `Cargo.lock` and
  `config/quickshell/Core/Constants.qml`; note user-visible changes under
  `## [Unreleased]` in `CHANGELOG.md`.
