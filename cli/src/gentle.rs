//! Gentle Shell desktop, the opt-in `gentle-shell` component: a native Rust +
//! GPUI workspace for AI coding agents
//! (<https://github.com/Gentleman-Programming/gentle-shell-gpui>).
//!
//! The desktop app is installed from its latest GitHub release into
//! `~/.local/share/gentle-shell-gpui` (linked from `~/.local/bin`, with a menu
//! entry and an icon), and the terminal agent it drives (`gentle-shell`, the
//! npm package `gentle-pi`) into `~/.local`. Nothing here needs root, and every
//! failure only warns. `gentle-shell setup` is not run: the app's own first-run
//! setup finishes the configuration.

use std::collections::BTreeSet;
use std::fs;
use std::os::unix::fs::{symlink, PermissionsExt};
use std::path::{Path, PathBuf};

use crate::github::{self, Release};
use crate::install::{enabled, strs, temp_dir, Ctx};
use crate::manifest::Manifest;
use crate::process;

pub(crate) const COMPONENT: &str = "gentle-shell";
const RELEASES: &str =
    "https://api.github.com/repos/Gentleman-Programming/gentle-shell-gpui/releases/latest";
const BINARY: &str = "gentle-shell-gpui";
const NPM_PACKAGE: &str = "gentle-pi";
const AGENT: &str = "gentle-shell";
const VERSION_MARKER: &str = ".version";

/// Install Gentle Shell (the agent and the desktop app) when the component is
/// enabled. `refresh` (an update) reinstalls the agent even when present.
pub(crate) fn configure(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
    no_packages: bool,
    refresh: bool,
) {
    if !enabled(manifest, disabled, COMPONENT) {
        ctx.info("Skipping Gentle Shell (component disabled).");
        return;
    }
    if no_packages {
        ctx.info("Skipping Gentle Shell (--no-packages).");
        return;
    }
    if ctx.dry_run {
        println!(
            "[dry-run] would install {NPM_PACKAGE} with npm into {} and download the latest Gentle Shell desktop release into {}",
            local_prefix(&ctx.home).display(),
            app_dir(&ctx.home).display()
        );
        return;
    }

    ctx.info("Installing Gentle Shell...");
    install_agent(ctx, refresh);
    install_app(ctx);
}

fn local_prefix(home: &Path) -> PathBuf {
    home.join(".local")
}

fn app_dir(home: &Path) -> PathBuf {
    home.join(".local/share").join(BINARY)
}

fn find_agent(home: &Path) -> Option<PathBuf> {
    process::which(AGENT).or_else(|| {
        let local = home.join(".local/bin").join(AGENT);
        local.is_file().then_some(local)
    })
}

fn install_agent(ctx: &Ctx, refresh: bool) {
    if !refresh && find_agent(&ctx.home).is_some() {
        ctx.ok("The Gentle Shell agent is already installed.");
        return;
    }
    if process::which("npm").is_none() {
        ctx.warn(
            "npm not found in PATH; could not install the Gentle Shell agent (gentle-pi). It needs Node.js 22.19+ with npm.",
        );
        return;
    }
    let prefix = local_prefix(&ctx.home).to_string_lossy().to_string();
    let installed = ctx.run(
        "npm",
        &strs([
            "install",
            "-g",
            "--prefix",
            prefix.as_str(),
            NPM_PACKAGE,
            "--allow-scripts=gentle-pi",
        ]),
    );
    if installed {
        ctx.ok("Gentle Shell agent installed.");
    } else {
        ctx.warn(
            "Could not install the Gentle Shell agent (npm install -g gentle-pi). Re-run the installer later.",
        );
    }
}

/// The release archive suffix for this machine, or `None` when upstream ships
/// no desktop build for it.
fn release_suffix(arch: &str) -> Option<&'static str> {
    match arch {
        "x86_64" => Some("-linux-x86_64.tar.gz"),
        _ => None,
    }
}

/// The desktop archive of a release. Upstream also publishes
/// `gentle-shell-server-*` assets, which are never matched.
fn select_asset<'a>(release: &'a Release, suffix: &str) -> Option<&'a github::Asset> {
    release.find_asset(|name| name.starts_with("gentle-shell-gpui-") && name.ends_with(suffix))
}

/// Whether the installed version marker already equals the latest tag
/// (a leading `v` is ignored).
fn is_current(installed: Option<&str>, latest: &str) -> bool {
    let normalize = |tag: &str| tag.trim().trim_start_matches('v').to_string();
    let latest = normalize(latest);
    !latest.is_empty() && installed.is_some_and(|installed| normalize(installed) == latest)
}

fn installed_version(dir: &Path) -> Option<String> {
    fs::read_to_string(dir.join(VERSION_MARKER))
        .ok()
        .map(|text| text.trim().to_string())
        .filter(|text| !text.is_empty())
}

fn install_app(ctx: &Ctx) {
    let Some(suffix) = release_suffix(std::env::consts::ARCH) else {
        ctx.warn(&format!(
            "Gentle Shell has no desktop build for {}; skipping the desktop app.",
            std::env::consts::ARCH
        ));
        return;
    };
    let target = app_dir(&ctx.home);
    let Some(release) = github::fetch_latest(RELEASES) else {
        ctx.warn("Could not read the latest Gentle Shell release from GitHub. Re-run the installer later.");
        return;
    };
    if release.tag.is_empty() {
        ctx.warn("The latest Gentle Shell release has no version tag; skipping the desktop app.");
        return;
    }
    if target.join(BINARY).is_file()
        && is_current(installed_version(&target).as_deref(), &release.tag)
    {
        ctx.ok(&format!(
            "Gentle Shell desktop {} is up to date.",
            release.tag
        ));
        // Keep the link and menu entry healthy even when nothing is downloaded.
        integrate(ctx, &target);
        return;
    }
    let Some(asset) = select_asset(&release, suffix) else {
        ctx.warn("The latest Gentle Shell release has no Linux desktop archive; skipping it.");
        return;
    };

    let Ok(temp) = temp_dir("mixtap3-gentle") else {
        ctx.warn("Could not create a temporary directory for Gentle Shell.");
        return;
    };
    let work = temp.path();
    let archive = work.join(&asset.name);
    if !github::download(ctx, &asset.url, &archive) {
        ctx.warn("Could not download Gentle Shell desktop. Re-run the installer later.");
        return;
    }
    match &asset.sha256 {
        Some(expected) => {
            if !github::verify_sha256(&archive, expected) {
                ctx.warn("Gentle Shell checksum mismatch; discarding the download.");
                return;
            }
        }
        None => ctx.info("The release lists no checksum for Gentle Shell; skipping verification."),
    }

    let extract = work.join("extract");
    if fs::create_dir_all(&extract).is_err() {
        ctx.warn("Could not prepare the Gentle Shell extraction directory.");
        return;
    }
    let archive_string = archive.to_string_lossy().to_string();
    let extract_string = extract.to_string_lossy().to_string();
    if !ctx.run(
        "tar",
        &strs([
            "-xzf",
            archive_string.as_str(),
            "-C",
            extract_string.as_str(),
            "--no-same-owner",
        ]),
    ) {
        ctx.warn("Could not extract the Gentle Shell archive.");
        return;
    }
    let Some(binary) = github::find_file(&extract, BINARY) else {
        ctx.warn("The Gentle Shell archive has no gentle-shell-gpui binary; skipping it.");
        return;
    };
    let Some(payload) = binary.parent() else {
        return;
    };
    if let Err(error) = swap_in(payload, &target, &release.tag) {
        ctx.warn(&format!("Could not install Gentle Shell desktop: {error}"));
        return;
    }
    integrate(ctx, &target);
    ctx.ok(&format!("Gentle Shell desktop {} installed.", release.tag));
}

/// Copy `payload` next to `target`, then swap it in, so the old copy is only
/// removed once the new one is complete. The version marker is written last.
fn swap_in(payload: &Path, target: &Path, tag: &str) -> std::io::Result<()> {
    let parent = target
        .parent()
        .ok_or_else(|| std::io::Error::other("no parent directory"))?;
    fs::create_dir_all(parent)?;
    let staging = parent.join(format!(".{BINARY}.new"));
    let old = parent.join(format!(".{BINARY}.old"));
    let _ = fs::remove_dir_all(&staging);
    let _ = fs::remove_dir_all(&old);
    copy_dir(payload, &staging)?;
    let binary = staging.join(BINARY);
    let mut mode = fs::metadata(&binary)?.permissions();
    mode.set_mode(mode.mode() | 0o755);
    fs::set_permissions(&binary, mode)?;
    fs::write(staging.join(VERSION_MARKER), format!("{tag}\n"))?;

    let had_old = target.exists();
    if had_old {
        fs::rename(target, &old)?;
    }
    if let Err(error) = fs::rename(&staging, target) {
        if had_old {
            let _ = fs::rename(&old, target);
        }
        let _ = fs::remove_dir_all(&staging);
        return Err(error);
    }
    let _ = fs::remove_dir_all(&old);
    Ok(())
}

fn copy_dir(from: &Path, to: &Path) -> std::io::Result<()> {
    fs::create_dir_all(to)?;
    for entry in fs::read_dir(from)? {
        let entry = entry?;
        let source = entry.path();
        let destination = to.join(entry.file_name());
        let kind = entry.file_type()?;
        if kind.is_dir() {
            copy_dir(&source, &destination)?;
        } else if kind.is_symlink() {
            symlink(fs::read_link(&source)?, &destination)?;
        } else {
            fs::copy(&source, &destination)?;
        }
    }
    Ok(())
}

/// Link the binary into `~/.local/bin` and install the menu entry.
fn integrate(ctx: &Ctx, target: &Path) {
    let binary = target.join(BINARY);
    let bin_dir = ctx.home.join(".local/bin");
    let link = bin_dir.join(BINARY);
    let linked = fs::create_dir_all(&bin_dir).is_ok() && {
        let _ = fs::remove_file(&link);
        symlink(&binary, &link).is_ok()
    };
    if !linked {
        ctx.warn("Could not link gentle-shell-gpui into ~/.local/bin.");
    }
    if let Err(error) = install_desktop_entry(&ctx.home, target, &binary) {
        ctx.warn(&format!(
            "Could not install the Gentle Shell menu entry: {error}"
        ));
    }
}

/// Every file under `dir` with one of `extensions`, in a stable order.
fn find_by_extension(dir: &Path, extensions: &[&str]) -> Vec<PathBuf> {
    let mut found = Vec::new();
    let mut stack = vec![dir.to_path_buf()];
    while let Some(current) = stack.pop() {
        let Ok(entries) = fs::read_dir(&current) else {
            continue;
        };
        for entry in entries.flatten() {
            let path = entry.path();
            if path.is_dir() {
                stack.push(path);
            } else if path
                .extension()
                .and_then(|extension| extension.to_str())
                .is_some_and(|extension| extensions.contains(&extension))
            {
                found.push(path);
            }
        }
    }
    found.sort();
    found
}

/// Pick the icon: an SVG if there is one, else the PNG whose name best
/// matches the app, else the first PNG.
fn pick_icon(candidates: &[PathBuf]) -> Option<&PathBuf> {
    let extension = |path: &PathBuf| {
        path.extension()
            .and_then(|extension| extension.to_str())
            .unwrap_or_default()
            .to_string()
    };
    let named = |path: &&PathBuf| {
        path.file_stem()
            .and_then(|stem| stem.to_str())
            .is_some_and(|stem| stem.contains("gentle-shell") || stem.contains("gentle_shell"))
    };
    candidates
        .iter()
        .filter(|path| extension(path) == "svg")
        .find(named)
        .or_else(|| candidates.iter().find(|path| extension(path) == "svg"))
        .or_else(|| {
            candidates
                .iter()
                .filter(|path| extension(path) == "png")
                .find(named)
        })
        .or_else(|| candidates.iter().find(|path| extension(path) == "png"))
}

fn install_desktop_entry(home: &Path, target: &Path, binary: &Path) -> std::io::Result<()> {
    let icons = find_by_extension(target, &["svg", "png"]);
    let icon = pick_icon(&icons).cloned();
    let content = match find_by_extension(target, &["desktop"]).first() {
        Some(file) => rewrite_desktop(&fs::read_to_string(file)?, binary, icon.as_deref()),
        None => default_desktop(binary, icon.as_deref()),
    };
    let dir = home.join(".local/share/applications");
    fs::create_dir_all(&dir)?;
    fs::write(dir.join(format!("{BINARY}.desktop")), content)
}

/// Quote a path for an `Exec=` line when it needs it.
fn exec_path(path: &Path) -> String {
    let text = path.to_string_lossy();
    if text.contains([
        ' ', '\t', '"', '\'', '\\', '$', '`', '<', '>', '~', '|', '&', ';', '*', '?', '#', '(', ')',
    ]) {
        let escaped = text
            .replace('\\', "\\\\")
            .replace('"', "\\\"")
            .replace('$', "\\$")
            .replace('`', "\\`");
        format!("\"{escaped}\"")
    } else {
        text.into_owned()
    }
}

/// Point `Exec=` at the absolute binary (keeping its arguments and field
/// codes) and `Icon=` at the installed icon. Other keys are kept as they are;
/// missing `Exec`/`Icon` keys are added to the main group.
fn rewrite_desktop(content: &str, binary: &Path, icon: Option<&Path>) -> String {
    let exec = exec_path(binary);
    let mut out = Vec::new();
    let mut in_main = false;
    let mut seen_main = false;
    let mut has_exec = false;
    let mut has_icon = false;
    let close_main = |out: &mut Vec<String>, has_exec: bool, has_icon: bool| {
        if !has_exec {
            out.push(format!("Exec={exec}"));
        }
        if !has_icon {
            if let Some(icon) = icon {
                out.push(format!("Icon={}", icon.display()));
            }
        }
    };
    for line in content.lines() {
        if line.starts_with('[') {
            if in_main {
                close_main(&mut out, has_exec, has_icon);
            }
            in_main = line.trim() == "[Desktop Entry]";
            seen_main |= in_main;
            out.push(line.to_string());
            continue;
        }
        if in_main {
            if let Some(value) = line.strip_prefix("Exec=") {
                has_exec = true;
                out.push(format!("Exec={}", replace_command(value, &exec)));
                continue;
            }
            if line.starts_with("Icon=") {
                has_icon = true;
                if let Some(icon) = icon {
                    out.push(format!("Icon={}", icon.display()));
                    continue;
                }
            }
        }
        out.push(line.to_string());
    }
    if in_main {
        close_main(&mut out, has_exec, has_icon);
    }
    if !seen_main {
        return default_desktop(binary, icon);
    }
    out.push(String::new());
    out.join("\n")
}

/// Replace the program of an `Exec=` value, keeping the rest of the line.
fn replace_command(value: &str, exec: &str) -> String {
    let value = value.trim_start();
    let end = if let Some(rest) = value.strip_prefix('"') {
        // Quoted program: up to the closing quote (skipping escaped ones).
        let mut escaped = false;
        let mut end = value.len();
        for (index, character) in rest.char_indices() {
            if escaped {
                escaped = false;
            } else if character == '\\' {
                escaped = true;
            } else if character == '"' {
                end = index + 2;
                break;
            }
        }
        end
    } else {
        value.find(char::is_whitespace).unwrap_or(value.len())
    };
    format!("{exec}{}", &value[end..])
}

fn default_desktop(binary: &Path, icon: Option<&Path>) -> String {
    let mut text = format!(
        "[Desktop Entry]\nType=Application\nName=Gentle Shell\nComment=Desktop workspace for AI coding agents\nExec={}\n",
        exec_path(binary)
    );
    if let Some(icon) = icon {
        text.push_str(&format!("Icon={}\n", icon.display()));
    }
    text.push_str("Terminal=false\nCategories=Development;\n");
    text
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::github::Asset;

    fn asset(name: &str) -> Asset {
        Asset {
            name: name.to_string(),
            url: format!("https://example.test/{name}"),
            sha256: None,
        }
    }

    fn release(names: &[&str]) -> Release {
        Release {
            tag: "v0.1.36".to_string(),
            assets: names.iter().map(|name| asset(name)).collect(),
        }
    }

    #[test]
    fn selects_the_desktop_archive_only() {
        let release = release(&[
            "gentle-shell-server-0.1.36-linux-x86_64.tar.gz",
            "gentle-shell-gpui-0.1.36-macos-aarch64.tar.gz",
            "gentle-shell-gpui-0.1.36-linux-aarch64.tar.gz",
            "gentle-shell-gpui-0.1.36-linux-x86_64.tar.gz",
        ]);
        let suffix = release_suffix("x86_64").expect("x86_64 is supported");
        assert_eq!(
            select_asset(&release, suffix).map(|a| a.name.as_str()),
            Some("gentle-shell-gpui-0.1.36-linux-x86_64.tar.gz")
        );
    }

    #[test]
    fn ignores_server_assets_and_other_arches() {
        let release = release(&[
            "gentle-shell-server-0.1.36-linux-x86_64.tar.gz",
            "gentle-shell-gpui-0.1.36-linux-aarch64.tar.gz",
        ]);
        assert!(select_asset(&release, "-linux-x86_64.tar.gz").is_none());
        assert!(release_suffix("aarch64").is_none());
    }

    #[test]
    fn compares_versions_ignoring_the_v_prefix() {
        assert!(is_current(Some("v0.1.36\n"), "v0.1.36"));
        assert!(is_current(Some("0.1.36"), "v0.1.36"));
        assert!(!is_current(Some("v0.1.35"), "v0.1.36"));
        assert!(!is_current(None, "v0.1.36"));
        assert!(!is_current(Some(""), ""));
    }

    #[test]
    fn reads_the_version_marker() {
        let dir = tempfile::tempdir().expect("tempdir");
        assert_eq!(installed_version(dir.path()), None);
        fs::write(dir.path().join(VERSION_MARKER), "v0.1.36\n").expect("marker");
        assert_eq!(installed_version(dir.path()).as_deref(), Some("v0.1.36"));
    }

    #[test]
    fn rewrites_exec_and_icon_keeping_field_codes() {
        let source = "[Desktop Entry]\nName=Gentle Shell\nExec=gentle-shell-gpui %U\nIcon=gentle-shell\nCategories=Development;\n\n[Desktop Action new]\nExec=gentle-shell-gpui --new\n";
        let out = rewrite_desktop(
            source,
            Path::new("/home/u/.local/bin/gentle-shell-gpui"),
            Some(Path::new("/home/u/.local/share/gentle-shell-gpui/icon.png")),
        );
        assert!(out.contains("Exec=/home/u/.local/bin/gentle-shell-gpui %U\n"));
        assert!(out.contains("Icon=/home/u/.local/share/gentle-shell-gpui/icon.png\n"));
        assert!(out.contains("Categories=Development;"));
        // Other groups are untouched.
        assert!(out.contains("[Desktop Action new]\nExec=gentle-shell-gpui --new"));
    }

    #[test]
    fn adds_missing_keys_and_quotes_odd_paths() {
        let out = rewrite_desktop(
            "[Desktop Entry]\nName=Gentle Shell\n",
            Path::new("/home/a b/bin/gentle-shell-gpui"),
            Some(Path::new("/x/icon.svg")),
        );
        assert!(out.contains("Exec=\"/home/a b/bin/gentle-shell-gpui\"\n"));
        assert!(out.contains("Icon=/x/icon.svg\n"));
        assert_eq!(
            replace_command("\"/old path/app\" %F", "/new/app"),
            "/new/app %F"
        );
    }

    #[test]
    fn writes_a_desktop_file_when_the_archive_has_none() {
        let out = default_desktop(
            Path::new("/b/gentle-shell-gpui"),
            Some(Path::new("/i/icon.png")),
        );
        assert!(out.contains("Name=Gentle Shell"));
        assert!(out.contains("Exec=/b/gentle-shell-gpui\n"));
        assert!(out.contains("Icon=/i/icon.png\n"));
        assert!(out.contains("Categories=Development;"));
        assert_eq!(
            rewrite_desktop("garbage", Path::new("/b/app"), None),
            default_desktop(Path::new("/b/app"), None)
        );
    }

    #[test]
    fn prefers_svg_then_named_png() {
        let icons = vec![
            PathBuf::from("/a/other.png"),
            PathBuf::from("/a/gentle-shell-gpui.png"),
        ];
        assert_eq!(
            pick_icon(&icons),
            Some(&PathBuf::from("/a/gentle-shell-gpui.png"))
        );
        let icons = vec![PathBuf::from("/a/x.png"), PathBuf::from("/a/y.svg")];
        assert_eq!(pick_icon(&icons), Some(&PathBuf::from("/a/y.svg")));
        assert_eq!(pick_icon(&[]), None);
    }

    #[test]
    fn swaps_the_install_directory_and_writes_the_marker() {
        let temp = tempfile::tempdir().expect("tempdir");
        let payload = temp.path().join("payload");
        fs::create_dir_all(payload.join("assets")).expect("payload");
        fs::write(payload.join(BINARY), "#!/bin/sh\n").expect("binary");
        fs::write(payload.join("assets/icon.png"), "png").expect("icon");
        let target = temp.path().join("share").join(BINARY);
        fs::create_dir_all(&target).expect("old");
        fs::write(target.join("stale"), "old").expect("stale");

        swap_in(&payload, &target, "v0.1.36").expect("swap");
        assert!(target.join(BINARY).is_file());
        assert!(target.join("assets/icon.png").is_file());
        assert!(!target.join("stale").exists());
        assert_eq!(installed_version(&target).as_deref(), Some("v0.1.36"));
        assert!(!temp
            .path()
            .join("share")
            .join(format!(".{BINARY}.old"))
            .exists());
        assert!(
            fs::metadata(target.join(BINARY))
                .expect("meta")
                .permissions()
                .mode()
                & 0o100
                != 0
        );
    }
}
