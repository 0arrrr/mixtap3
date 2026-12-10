//! Elcat Studio, the opt-in `elcat-studio` component: a GTK app to preview,
//! adjust and record Elgato cameras. It is not in the AUR, so it is built from
//! its Git repository with the repository's own PKGBUILD (`makepkg -si`),
//! which also installs its dependencies, menu entry and udev rule.

use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};

use crate::install::{enabled, strs, Ctx};
use crate::manifest::Manifest;
use crate::process;

pub(crate) const COMPONENT: &str = "elcat-studio";
const REPO_URL: &str = "https://github.com/oarpy/elcat-studio.git";
const REPO_REF: &str = "trunk";
const PKGBUILD_DIR: &str = "packaging/arch";
const PACKAGE: &str = "elcat-studio-git";

/// Build and install Elcat Studio when the component is enabled and the
/// installed package is not already at the commit its PKGBUILD builds.
pub(crate) fn configure(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
    no_packages: bool,
) {
    if !enabled(manifest, disabled, COMPONENT) {
        ctx.info("Skipping Elcat Studio (component disabled).");
        return;
    }
    if no_packages {
        ctx.info("Skipping Elcat Studio (--no-packages).");
        return;
    }
    let checkout = checkout_dir(&ctx.home);
    if ctx.dry_run {
        println!(
            "[dry-run] would clone {REPO_URL} ({REPO_REF}) into {} and build and install {PACKAGE} with makepkg",
            checkout.display()
        );
        return;
    }

    ctx.info("Installing Elcat Studio (Elgato cameras)...");
    if !sync_checkout(ctx, &checkout) {
        ctx.warn(&format!(
            "Could not download Elcat Studio from {REPO_URL}. Re-run the installer later."
        ));
        return;
    }
    let build_dir = checkout.join(PKGBUILD_DIR);
    let Ok(pkgbuild) = fs::read_to_string(build_dir.join("PKGBUILD")) else {
        ctx.warn("Elcat Studio has no PKGBUILD at packaging/arch; skipping it.");
        return;
    };
    if up_to_date(&pkgbuild) {
        ctx.ok("Elcat Studio is up to date.");
        return;
    }

    ctx.info("Building Elcat Studio from source (this takes a few minutes)...");
    let built = ctx.run_in(
        "makepkg",
        &strs([
            "--syncdeps",
            "--install",
            "--needed",
            "--noconfirm",
            "--nocheck",
            "--cleanbuild",
            "--clean",
        ]),
        &build_dir,
    );
    if !built {
        ctx.warn(&format!(
            "Could not build Elcat Studio. To retry: cd {} && makepkg -si",
            build_dir.display()
        ));
        return;
    }
    // The package ships a udev rule for Elgato video and HID devices.
    if !ctx.chroot {
        let _ = ctx.run_quiet("sudo", &strs(["udevadm", "control", "--reload"]));
    }
    ctx.ok("Elcat Studio installed. Replug the camera once so it gets the new permissions.");
}

fn checkout_dir(home: &Path) -> PathBuf {
    std::env::var_os("XDG_CACHE_HOME")
        .map(PathBuf::from)
        .filter(|path| path.is_absolute())
        .unwrap_or_else(|| home.join(".cache"))
        .join("mixtap3")
        .join("elcat-studio")
}

/// Clone the repository, or bring an existing clone to the tip of its
/// branch. The clone belongs to the installer, so local changes are dropped;
/// untracked files (makepkg's source cache) stay and speed up the next build.
fn sync_checkout(ctx: &Ctx, checkout: &Path) -> bool {
    let dir = checkout.to_string_lossy().to_string();
    let origin = process::output("git", &["-C", &dir, "config", "--get", "remote.origin.url"])
        .filter(|output| output.status.success())
        .map(|output| String::from_utf8_lossy(&output.stdout).trim().to_string());
    if origin.as_deref() == Some(REPO_URL) {
        if ctx.run(
            "git",
            &strs(["-C", &dir, "fetch", "--depth", "1", "origin", REPO_REF]),
        ) && ctx.run("git", &strs(["-C", &dir, "reset", "--hard", "FETCH_HEAD"]))
        {
            return true;
        }
        ctx.warn("Could not update the Elcat Studio clone; cloning it again.");
    }
    if checkout.exists() && fs::remove_dir_all(checkout).is_err() {
        return false;
    }
    if let Some(parent) = checkout.parent() {
        let _ = fs::create_dir_all(parent);
    }
    ctx.run(
        "git",
        &strs([
            "clone", "--depth", "1", "--branch", REPO_REF, REPO_URL, &dir,
        ]),
    )
}

/// Is the installed package built from the commit the PKGBUILD would build
/// now? Unknown counts as not up to date.
fn up_to_date(pkgbuild: &str) -> bool {
    let Some(installed) = process::output("pacman", &["-Q", PACKAGE])
        .filter(|output| output.status.success())
        .and_then(|output| installed_commit(&String::from_utf8_lossy(&output.stdout)))
    else {
        return false;
    };
    let Some((url, reference)) = git_source(pkgbuild) else {
        return false;
    };
    process::output("git", &["ls-remote", &url, &reference])
        .filter(|output| output.status.success())
        .and_then(|output| {
            String::from_utf8_lossy(&output.stdout)
                .split_whitespace()
                .next()
                .map(str::to_string)
        })
        .is_some_and(|remote| remote.starts_with(&installed))
}

/// The short commit in a `-git` package version, from `pacman -Q` output:
/// `elcat-studio-git r12.abc1234-1` gives `abc1234`.
fn installed_commit(pacman_q: &str) -> Option<String> {
    let version = pacman_q.split_whitespace().nth(1)?;
    let (version, _pkgrel) = version.rsplit_once('-')?;
    let (_, commit) = version.rsplit_once('.')?;
    (commit.len() >= 7 && commit.chars().all(|c| c.is_ascii_hexdigit())).then(|| commit.to_string())
}

/// The Git URL and the ref the PKGBUILD's first uncommented `git+` source
/// builds: `refs/heads/<branch>` for `#branch=`, otherwise `HEAD`.
fn git_source(pkgbuild: &str) -> Option<(String, String)> {
    let line = pkgbuild
        .lines()
        .map(str::trim)
        .find(|line| line.starts_with("source=") && line.contains("git+"))?;
    let start = line.find("git+")? + "git+".len();
    let rest = &line[start..];
    let end = rest.find(['"', '\'', ')', ' ']).unwrap_or(rest.len());
    let source = &rest[..end];
    let (url, fragment) = source.split_once('#').unwrap_or((source, ""));
    let reference = match fragment.strip_prefix("branch=") {
        Some(branch) if !branch.is_empty() => format!("refs/heads/{branch}"),
        _ => "HEAD".to_string(),
    };
    Some((url.to_string(), reference))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reads_the_commit_of_an_installed_git_package() {
        assert_eq!(
            installed_commit("elcat-studio-git r12.d639552-1\n").as_deref(),
            Some("d639552")
        );
        assert_eq!(installed_commit("elcat-studio-git 1.0-1"), None);
        assert_eq!(installed_commit(""), None);
    }

    #[test]
    fn reads_the_git_source_of_the_pkgbuild() {
        let pkgbuild = r#"
pkgname=elcat-studio-git
source=("elcat-studio::git+https://github.com/oarpy/elcat-studio.git#branch=ccr-ff315b1b-y9vcf7")
# source=("elcat-studio::git+ssh://git@github.com/oarpy/elcat-studio.git#branch=other")
"#;
        assert_eq!(
            git_source(pkgbuild),
            Some((
                "https://github.com/oarpy/elcat-studio.git".to_string(),
                "refs/heads/ccr-ff315b1b-y9vcf7".to_string()
            ))
        );
        assert_eq!(
            git_source("source=('git+https://example.com/x.git')"),
            Some(("https://example.com/x.git".to_string(), "HEAD".to_string()))
        );
        assert_eq!(git_source("source=(\"x.tar.gz\")"), None);
    }

    #[test]
    fn caches_the_clone_under_the_home_cache() {
        let dir = checkout_dir(Path::new("/home/ana"));
        assert!(dir.ends_with("mixtap3/elcat-studio"));
    }
}
