---
name: mixtap3-quickshell
description: Mixtap3's Quickshell (QML) desktop shell - the bar styles, widgets/modules, singleton services, IPC and the Python/shell helper scripts. Use when creating or changing a widget, bar, panel, setting, lock screen or any QML under config/quickshell (or ~/.config/quickshell on an installed system).
---

# Quickshell shell

Location: `config/quickshell/` in the repo, `~/.config/quickshell/` on an
installed system (replaced by `mixtap3 update`; a backup goes to
`~/.mixtap3_backup/<timestamp>`). Restart the shell with `killall qs; qs &`
or reload Hyprland.

## Layout

- `shell.qml`: `ShellRoot`, bar selection (`Island`, `Convex`, `Gaming`
  styles), `IpcHandler`s (`target: "widgets"`, `osd`, ...).
- `Core/Services/*.qml`: `pragma Singleton` services (AppState, SettingsService,
  WallpaperManager, HyprlandService, AudioService, NotificationService, ...).
  Import with `import qs.Core.Services`.
- `Core/Components/`: themed building blocks (ThemedText, ThemedButton,
  Card, AppWindow pieces, SvgIcon). Reuse them instead of raw QtQuick items.
- `Core/Windows/`: `ShellModules.qml` registers every widget with a
  `WidgetLoader { widgetId: "..."; sourceComponent: Component { ... } }`;
  `AppState` opens and closes them by id.
- `Core/Theme.qml`, `Core/Constants.qml` (`appVersion`, must match the CLI).
- `Modules/<Name>/`: one folder per feature, with `Components/` and
  `scripts/` subfolders.
- `Scripts/`: Python and shell helpers (theme pipeline, system info, AUR
  helper, component gating).
- `assets/*.svg`: icons used through `SvgIcon`.

## Patterns

- External commands go through `Process` with an argument array. Never build
  a shell string from user data; pass values as positional args to
  `sh -c '... "$1"' name value`.
- Persisted UI settings live in `~/.cache/quickshell/settings_prefs.json`
  through `SettingsService`; save on change when `settingsLoaded`.
- Open widgets from outside: `qs ipc call widgets toggle <widgetId>`.
- Keep every colour from `Theme`; never hard-code colours in modules.
- New widget: create `Modules/<Name>/<Name>.qml`, register it in
  `ShellModules.qml`, add a keybind in `config/hypr/keybinds.lua` with a
  `-- # Description` comment so the cheat sheet lists it.

## Checks

QML has no unit tests here: start `qs` from a terminal and read its log for
errors. Python helpers are covered by `python -m unittest discover -s tests`.
