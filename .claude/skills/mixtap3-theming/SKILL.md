---
name: mixtap3-theming
description: How Mixtap3 turns a wallpaper into a colour scheme and applies it to every app - generate_theme.py, colorscheme.json, the theme appliers (kitty, gtk, qt, nvim, hyprland, starship, btop, lazygit, obsidian, sddm), fonts and the wallpaper selector. Use when adding an app to the theme, debugging colours, or changing wallpapers.
---

# Wallpaper and theme pipeline

1. A wallpaper is picked in the selector (or the installer picks a random one
   from `~/Pictures/Wallpapers`). Its name is saved in
   `~/.cache/quickshell/current_wallpaper` (and `/var/tmp/sddm-theme/` for the
   login screen) and shown with `awww img`.
2. `Scripts/theme/generate_theme.py <image> True` extracts the palette
   (ImageMagick, `theme_extractors/`) and writes
   `~/.cache/quickshell/colorscheme.json` plus dark/light variants.
3. `Scripts/theme/apply_theme.py` loads that JSON, derives the full set of
   colours (`build_colors`) and calls `apply(home, colors)` of every applier
   in `theme_appliers/` whose component is enabled (`mixtap3_components.enabled`).
4. `Core/Theme.qml` reloads the scheme for the shell itself.

## Adding an app to the theme

1. Create `Scripts/theme/theme_appliers/<app>.py` with `apply(home, colors)`.
   Write the app's config atomically and only the colour part; signal the app
   to reload if it supports it, ignoring errors.
2. Register it in `APPLIERS` in `apply_theme.py`.
3. Map it in the `theme` column of its component in `components.tsv` (CI
   fails on appliers that belong to no component).
4. Add a test like `tests/test_btop_applier.py`.

## Debugging

- Re-run by hand: `python3 ~/.config/quickshell/Scripts/theme/apply_theme.py`.
- Missing colours usually mean the component is disabled in
  `~/.config/mixtap3/preferences.conf` or the cache JSON is missing.
- Fonts: `Scripts/theme/apply_font.py` (`font` column); cursor:
  `apply_cursor.py`.
