---
name: mixtap3-troubleshooting
description: Diagnose a Mixtap3 desktop - mixtap3 doctor, install and error logs, backups, preferences, SDDM, Quickshell, theme, wallpaper, packages and services. Use when something is broken or looks wrong on an installed Mixtap3 system, or after a failed install or update.
---

# Troubleshooting an installed system

Start with facts, not guesses:

```
mixtap3 doctor                 # environment, repo, config, packages
mixtap3 doctor --packages      # also checks every package in the lists
mixtap3 components list        # what is enabled / disabled / opt-in
```

## Where things are

| What | Path |
| --- | --- |
| Repo clone (bootstrap) | `~/.mixtap3` (path saved in `~/.config/mixtap3/repo`) |
| Preferences | `~/.config/mixtap3/preferences.conf`, AUR helper in `~/.config/mixtap3/aur-helper` |
| Full install/update log | `~/.local/state/mixtap3/install.log` |
| Warnings of the last run | `~/install_errors.log` |
| Backups of replaced files | `~/.mixtap3_backup/<timestamp>/` |
| Shell settings and caches | `~/.cache/quickshell/` (`settings_prefs.json`, `colorscheme.json`, `current_wallpaper`) |

## Common problems

- **No login screen**: `systemctl is-enabled sddm` must be `enabled`; fix with
  `sudo systemctl enable --force sddm.service`. Theme config in
  `/etc/sddm.conf`, theme in `/usr/share/sddm/themes/mixtap3-sddm`.
- **Black wallpaper**: check `~/.cache/quickshell/current_wallpaper` names a
  file in `~/Pictures/Wallpapers`; `awww query`; pick one in the selector.
- **Bar or widgets missing**: run `qs` in a terminal and read the QML errors.
- **Colours not applied**: `python3 ~/.config/quickshell/Scripts/theme/apply_theme.py`
  and check the component is enabled.
- **Package failures**: read the log, then rerun `mixtap3 update` (it retries
  the package lists). `--no-packages` skips them.
- **Engram not available in the agent**: `engram version`; for Claude Code
  `claude mcp list`; for OpenCode check `~/.config/opencode/opencode.json`;
  for Claude Desktop `~/.config/Claude/claude_desktop_config.json`.

Restore a file from the newest backup when an update broke a customisation.
