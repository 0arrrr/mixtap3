---
name: mixtap3-release
description: Versioning, changelog, CI and AUR packaging for Mixtap3 - the version that must match in three files, CHANGELOG conventions, the release workflow and the PKGBUILDs. Use when bumping the version, preparing a release, editing CI workflows or the AUR packages.
---

# Releases and packaging

## Version

The same version must be in:

- `cli/Cargo.toml` (`version = "X.Y.Z"`)
- `Cargo.lock` (the `mixtap3` package entry; run `cargo update -p mixtap3`
  or any cargo build after the bump)
- `config/quickshell/Core/Constants.qml` (`appVersion`)

`tests/test_version_sync.py` fails when they differ.

## Changelog

`CHANGELOG.md`, newest first. Add user-visible changes under
`## [Unreleased]` grouped as Added / Changed / Fixed, written for users.

## CI (`.github/workflows/`)

- `ci.yml`: Python tests, manifest validation, `compileall`, `bash -n`,
  `shellcheck --severity=error`, `cargo fmt --check`, `clippy -D warnings`,
  `cargo test`.
- `release.yml`: builds `mixtap3-<v>-<arch>.tar.gz`, `-runtime`, `-src` and
  `SHA256SUMS` (deterministic tarballs).
- `pages.yml`: publishes `site/`.

## AUR (`packaging/aur/`)

`mixtap3` (source), `mixtap3-bin`, `mixtap3-git`. After a release run
`./update-checksums.sh /path/to/SHA256SUMS X.Y.Z` and regenerate `.SRCINFO`
with `makepkg --printsrcinfo > .SRCINFO`. Follow the checklist in
`packaging/aur/README.md`.
