---
name: mixtap3-components
description: The Mixtap3 component system - the components.tsv manifest, optional and opt-in components, the preferences file and how the Rust CLI, Python helper and bash scripts read them. Use when adding, renaming or changing a component, its packages or paths, or when debugging why something is enabled, disabled or skipped.
---

# Components and preferences

## Manifest: `config/quickshell/components.tsv`

Tab-separated, header row required:

`id  label  category  core  paths  packages  theme  font  reload  description`

- `core`: `1` always installed, `0` optional (on by default), `opt` opt-in
  (off until the user picks it; used for the browser and AI agents).
- `category`: `core`, `terminal`, `desktop`, `apps`, `browser`, `ai`,
  `system`. Rows of a category must be contiguous: the selector prints a
  heading whenever the category changes.
- `paths`: repo-relative, comma-separated. `config/<name>` is copied to
  `~/.config/<name>`, `home/<file>` to `~/<file>`. Each `config/<name>` may
  belong to one component only.
- `packages`: packages skipped when the component is disabled. They must
  also be listed in `packages.txt` (official repos) or `packages-aur.txt`.
  Never put a package shared by two components in both rows: disabling one
  would skip it for the other.
- `theme`: theme appliers (`config/quickshell/Scripts/theme/theme_appliers/<name>.py`).
- `reload`: shell command run after install/update when enabled.

## Preferences: `~/.config/mixtap3/preferences.conf`

```
# Mixtap3 preferences v1
kitty          # one disabled component id per line
+claude-code   # an opt-in component the user turned on
```

`MIXTAP3_PREFS` overrides the path (tests and dry runs use it).

## Three readers, keep them in sync

| Reader | File | Used by |
| --- | --- | --- |
| Rust | `cli/src/manifest.rs`, `cli/src/prefs.rs` (`load_with`, `save`) | `mixtap3 install/update/components` |
| Python | `config/quickshell/Scripts/mixtap3_components.py` | theme gating at runtime, CI validation |
| Bash | `lib/components.sh`, `lib/selector.sh` | `install.sh` / `update.sh` compatibility |

A change to the format must land in all three, with tests in
`cli/src/*.rs`, `tests/test_components.py` and `tests/test_components_sh.py`.

## Adding a component

1. Add the row (right category block, `opt` if it should be off by default).
2. Add its packages to `packages.txt` / `packages-aur.txt`.
3. Add its files under `config/` or `home/` if any.
4. If it needs setup beyond copying files, add a step in
   `cli/src/install.rs` (and `cli/src/update.rs`) guarded by
   `enabled(manifest, disabled, "<id>")`.
5. Update the counts in `tests/test_components.py` and
   `tests/test_components_sh.py`, and `docs/COMPONENTS.md`.
6. Validate: `python config/quickshell/Scripts/mixtap3_components.py validate --repo-root .`
