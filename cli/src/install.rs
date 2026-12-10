use anyhow::{bail, Context, Result};
use std::collections::BTreeSet;
use std::env;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use crate::ai;
use crate::aur;
use crate::cassette::Step;
use crate::cli::InstallArgs;
use crate::elcat;
use crate::gentle;
use crate::manifest::Manifest;
use crate::prefs;
use crate::process;
use crate::repo;
use crate::selection::{self, Flags};
use crate::selector;
use crate::ui;

pub(crate) const GTK_THEME_URL: &str = "https://github.com/t4lentles5/material-gnome-theme.git";
pub(crate) const SDDM_THEME_URL: &str = "https://github.com/t4lentles5/tokyo-night-sddm.git";
pub(crate) const SDDM_THEME_DIR: &str = "/usr/share/sddm/themes/mixtap3-sddm";
const SERVICES: [&str; 3] = [
    "NetworkManager.service",
    "bluetooth.service",
    "power-profiles-daemon.service",
];

/// Root-owned copy of the battery script, and the only path the passwordless
/// sudoers rule allows. It must live outside the home directory: a rule that
/// points at a file the user can edit hands them root.
const BATTERY_HELPER_PATH: &str = "/usr/local/bin/mixtap3-battery-limit";

/// The sudoers rule this project owns. It is rewritten on install and update,
/// and removed when an older release left it in a state sudo cannot parse.
const BATTERY_RULE_PATH: &str = "/etc/sudoers.d/quickshell-battery";

/// Sections that complete the logo, in the order `run` prints them. The
/// weight is the share of the logo each one fills and `tau` how slowly the
/// colour creeps while it runs (long steps creep slowly).
const INSTALL_STEPS: [Step; 8] = [
    Step {
        title: "Packages",
        weight: 45.0,
        tau: 240.0,
    },
    Step {
        title: "System integration",
        weight: 4.0,
        tau: 10.0,
    },
    Step {
        title: "Dotfiles",
        weight: 4.0,
        tau: 6.0,
    },
    Step {
        title: "Wallpapers",
        weight: 14.0,
        tau: 60.0,
    },
    Step {
        title: "Theme and desktop",
        weight: 15.0,
        tau: 45.0,
    },
    Step {
        title: "AI agents",
        weight: 12.0,
        tau: 60.0,
    },
    Step {
        title: "Apps",
        weight: 8.0,
        tau: 180.0,
    },
    Step {
        title: "Services",
        weight: 6.0,
        tau: 8.0,
    },
];

pub fn run(root: &Path, args: InstallArgs) -> Result<u8> {
    // SAFETY: geteuid has no preconditions and cannot fail.
    if unsafe { libc::geteuid() } == 0 {
        bail!("run mixtap3 install as your normal user, not as root");
    }

    let version = repo::app_version(root).unwrap_or_else(|| "unknown".to_string());
    ui::header(&format!("Mixtap3 installer {version}"));

    let manifest = Manifest::load(&root.join(repo::MANIFEST_REL))?;
    validate_manifest(root, &manifest)?;

    let home = repo::home_dir()?;
    let ctx = Ctx::new(root, &home, args.dry_run);

    if let Some(helper) = &args.aur_helper {
        if !aur::valid(helper) {
            bail!("--aur-helper must be yay or paru");
        }
    }

    // In dry-run mode all preference writes go to a temporary copy so the real
    // file is never touched, exactly like install.sh.
    let (prefs_path, dry_prefs) = prepare_prefs(args.dry_run)?;

    let mut disabled = prefs::load_with(&prefs_path, &manifest)?;
    for warning in prefs::validate(&manifest, &disabled) {
        ctx.warn(&warning);
    }

    let flags = Flags {
        only: args.selection.only.clone(),
        include: args.selection.include.clone(),
        exclude: args.selection.exclude.clone(),
    };
    let has_flags = !flags.is_empty();
    disabled = selection::apply(&manifest, &disabled, &flags)?;
    if has_flags {
        prefs::save(&prefs_path, &disabled, &manifest)
            .context("could not save component preferences")?;
    }

    let Some(selected) = choose_components(
        &ctx,
        &manifest,
        &disabled,
        &prefs_path,
        &version,
        &args,
        has_flags,
    )?
    else {
        return Ok(0);
    };
    disabled = selected;

    ctx.section("Component selection");
    print_summary(&manifest, &disabled);
    if enabled(&manifest, &disabled, "zsh") {
        ctx.info("zsh will be set as your login shell.");
        if !enabled(&manifest, &disabled, "starship") {
            ctx.warn("Starship is disabled; zsh will use a basic prompt.");
        }
    }

    if ctx.chroot {
        ctx.info("Installing into a new system from the live ISO (chroot): services are enabled for the first boot.");
    }

    preflight(&ctx)?;
    // Every question is asked before the logo takes over the screen.
    let helper = resolve_aur_helper(&ctx, &args)?;

    // The logo stays on screen while the steps run and the details go to the
    // install log; it needs a real terminal, so a dry run and piped output
    // keep the plain log.
    let cassette = if ctx.dry_run {
        None
    } else {
        crate::cassette::Cassette::start(&INSTALL_STEPS)
    };

    ctx.section("Packages");
    install_packages(&ctx, &manifest, &disabled, &args, &helper);

    ctx.section("System integration");
    configure_ddc(&ctx, &manifest, &disabled);
    configure_battery(&ctx, &manifest, &disabled, args.no_packages, &helper);
    configure_hwcontrol(&ctx, &manifest, &disabled, args.no_packages, &helper);
    configure_tuya(&ctx, &manifest, &disabled, args.no_packages);

    ctx.section("Dotfiles");
    backup_dotfiles(&ctx, &manifest, &disabled)?;
    copy_dotfiles(&ctx, &manifest, &disabled)?;

    ctx.section("Wallpapers");
    install_wallpapers(&ctx);
    set_default_wallpaper(&ctx, &manifest, &disabled);

    ctx.section("Theme and desktop");
    configure_gtk(&ctx, &manifest, &disabled);
    configure_sddm(&ctx, &manifest, &disabled)?;
    configure_dunst(&ctx, &manifest, &disabled);
    configure_zsh(&ctx, &manifest, &disabled);

    if args.no_packages {
        ctx.info("Skipping Node.js installation (--no-packages).");
    } else if ctx.dry_run {
        println!("[dry-run] would install Node.js LTS with fnm");
    } else if process::which("fnm").is_some() {
        install_node(&ctx);
    } else {
        ctx.warn("fnm not found in PATH. Make sure ~/.local/bin is in your PATH and re-run.");
    }

    ctx.section("AI agents");
    ai::configure(&ctx, &manifest, &disabled, &helper, args.no_packages);

    ctx.section("Apps");
    elcat::configure(&ctx, &manifest, &disabled, args.no_packages);
    gentle::configure(&ctx, &manifest, &disabled, args.no_packages, false);

    ctx.section("Services");
    configure_services(&ctx, &manifest, &disabled);
    enable_sddm(&ctx, &manifest, &disabled);

    run_reloads(&ctx, &manifest, &disabled);

    if ctx.dry_run {
        ui::done("Dry run complete. No files or packages were changed.");
        ui::info(&format!(
            "Preferences that would be used: {}",
            prefs_path.display()
        ));
        ctx.section("Selection preview");
        print_summary(&manifest, &disabled);
        drop(dry_prefs);
        return Ok(0);
    }

    if let Some(cassette) = cassette {
        cassette.finish();
    }

    ui::finish("Installation complete");
    ui::ok(&format!("Backup saved at: {}", ctx.backup_dir.display()));
    print_summary(&manifest, &disabled);
    report_warnings(&ctx);
    let mut steps = vec![
        "Reboot to apply every change.",
        "Review docs/SETUP.md and add more wallpapers if you like.",
        "Run `mixtap3 update --pull` to get new versions.",
    ];
    if !ai::selected(&manifest, &disabled).is_empty() {
        steps.push("Open your AI agent: Engram memory and the Mixtap3 agents and skills are already connected.");
    }
    ui::next_steps(&steps);
    println!();

    if ctx.chroot {
        // The live ISO script reboots once the chroot is done.
        return Ok(0);
    }
    if args.selection.no_input {
        ctx.warn("Please remember to reboot later for all changes to take effect.");
    } else if ui::confirm("Reboot now?", false) {
        ctx.info("Rebooting system...");
        let rebooted = Command::new("sudo")
            .arg("reboot")
            .status()
            .map(|status| status.success())
            .unwrap_or(false);
        if !rebooted {
            ctx.warn("Could not reboot, please reboot manually for all changes to take effect.");
        }
    } else {
        ctx.warn("Please remember to reboot later for all changes to take effect.");
    }

    Ok(0)
}

/// Point at the warnings log when something went wrong, since the details
/// were hidden behind the logo.
fn report_warnings(ctx: &Ctx) {
    let Some(path) = &ctx.error_log else {
        return;
    };
    let count = fs::read_to_string(path)
        .map(|content| {
            content
                .lines()
                .filter(|line| !line.trim().is_empty())
                .count()
        })
        .unwrap_or(0);
    if count > 0 {
        ui::warn(&format!(
            "{count} warning(s) during the installation; see {}",
            path.display()
        ));
        if let Some(log) = crate::cassette::log_path().filter(|log| log.is_file()) {
            ui::info(&format!("Full installation log: {}", log.display()));
        }
    }
}

/// Whether the installer runs inside a chroot, such as a new system installed
/// from the live ISO. Services cannot be started there, only enabled.
pub(crate) fn in_chroot() -> bool {
    if let Ok(value) = env::var("MIXTAP3_CHROOT") {
        return !value.is_empty() && value != "0";
    }
    Command::new("systemd-detect-virt")
        .arg("--chroot")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|status| status.success())
        .unwrap_or(false)
}

/// Pick a random wallpaper from ~/Pictures/Wallpapers as the default, so the
/// first login already has a wallpaper and a matching colour scheme. A
/// wallpaper the user already chose is kept.
fn set_default_wallpaper(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) {
    let wallpaper_dir = ctx.home.join("Pictures/Wallpapers");
    let cache_dir = ctx.home.join(".cache/quickshell");
    let current_file = cache_dir.join("current_wallpaper");

    if let Ok(current) = fs::read_to_string(&current_file) {
        let current = current.trim();
        let path = if current.starts_with('/') {
            PathBuf::from(current)
        } else {
            wallpaper_dir.join(current)
        };
        if !current.is_empty() && path.is_file() {
            ctx.ok("Keeping the current wallpaper.");
            return;
        }
    }

    let mut images = Vec::new();
    collect_images(&wallpaper_dir, &mut images);
    images.sort();
    if images.is_empty() {
        if ctx.dry_run {
            println!(
                "[dry-run] would pick a random wallpaper from {}",
                wallpaper_dir.display()
            );
        } else {
            ctx.warn("No wallpapers found in ~/Pictures/Wallpapers; choose one after logging in.");
        }
        return;
    }

    let chosen = &images[(unique_suffix() % images.len() as u128) as usize];
    // Wallpapers directly in the folder are saved by name, like the selector
    // does; nested ones by full path.
    let name = match chosen.strip_prefix(&wallpaper_dir) {
        Ok(relative) if relative.components().count() == 1 => {
            relative.to_string_lossy().to_string()
        }
        _ => chosen.to_string_lossy().to_string(),
    };
    ctx.info(&format!("Default wallpaper: {name}"));
    if ctx.dry_run {
        println!("[dry-run] would write {}", current_file.display());
        return;
    }

    if fs::create_dir_all(&cache_dir).is_err() || fs::write(&current_file, &name).is_err() {
        ctx.warn("Could not save the default wallpaper.");
        return;
    }
    if enabled(manifest, disabled, "sddm") {
        let sddm_dir = Path::new("/var/tmp/sddm-theme");
        if fs::create_dir_all(sddm_dir).is_ok() {
            let _ = fs::write(sddm_dir.join("current_wallpaper"), &name);
        }
    }

    // Generate the colour scheme from the wallpaper and apply it to every
    // enabled component, as the wallpaper selector does.
    let scripts = ctx.home.join(".config/quickshell/Scripts/theme");
    let generator = scripts.join("generate_theme.py");
    let applier = scripts.join("apply_theme.py");
    if generator.is_file() && applier.is_file() {
        let chosen_string = chosen.to_string_lossy().to_string();
        let generator_string = generator.to_string_lossy().to_string();
        let applier_string = applier.to_string_lossy().to_string();
        let generated = ctx.run_quiet(
            "python3",
            &strs([generator_string.as_str(), chosen_string.as_str(), "True"]),
        );
        if generated && ctx.run_quiet("python3", &strs([applier_string.as_str()])) {
            ctx.ok("Colour scheme generated from the wallpaper.");
        } else {
            ctx.warn("Could not generate the colour scheme; it is created on the first login.");
        }
    }
    ctx.ok("Random wallpaper set as the default.");
}

/// Enable SDDM so the next boot opens the Mixtap3 login screen. It is only
/// enabled, never started: starting it would replace the installer's terminal.
/// Another display manager that holds display-manager.service is replaced.
pub(crate) fn enable_sddm(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) {
    if !enabled(manifest, disabled, "sddm") {
        ctx.info("Skipping SDDM (sddm component disabled).");
        return;
    }
    if ctx.dry_run {
        println!("[dry-run] sudo systemctl enable --force sddm.service");
        return;
    }
    if service_enabled("sddm.service") {
        ctx.ok("sddm.service is already enabled.");
        return;
    }
    if let Ok(current) = fs::read_link("/etc/systemd/system/display-manager.service") {
        if let Some(name) = current.file_name() {
            ctx.info(&format!(
                "Replacing {} with sddm as the login manager.",
                name.to_string_lossy()
            ));
        }
    }
    if ctx.run(
        "sudo",
        &strs(["systemctl", "enable", "--force", "sddm.service"]),
    ) {
        ctx.ok("sddm.service enabled; the login screen starts on the next boot.");
    } else {
        ctx.warn("Could not enable sddm.service. Run: sudo systemctl enable --force sddm.service");
    }
}

/// Create the preferences file used by the pipeline.
///
/// Dry runs get a temporary copy so the real file is never modified. The
/// returned guard removes the copy on drop.
pub(crate) fn prepare_prefs(dry_run: bool) -> Result<(PathBuf, Option<TempFile>)> {
    let real_prefs = prefs::default_path()?;
    if !dry_run {
        return Ok((real_prefs, None));
    }

    let path = env::temp_dir().join(format!(
        "mixtap3-prefs-{}-{}.conf",
        std::process::id(),
        unique_suffix()
    ));
    fs::write(&path, "").with_context(|| format!("could not create {}", path.display()))?;
    if real_prefs.is_file() {
        fs::copy(&real_prefs, &path).with_context(|| {
            format!(
                "could not copy {} to {}",
                real_prefs.display(),
                path.display()
            )
        })?;
    }
    Ok((path.clone(), Some(TempFile(path))))
}

fn choose_components(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
    prefs_path: &Path,
    version: &str,
    args: &InstallArgs,
    has_flags: bool,
) -> Result<Option<BTreeSet<String>>> {
    if args.selection.no_input {
        ctx.info("Using saved component preferences.");
        return Ok(Some(disabled.clone()));
    }

    let interactive = selector::available();
    let wants_selector = args.selection.select || (!has_flags && interactive);

    if wants_selector {
        if !interactive {
            ctx.warn("--select needs an interactive terminal; using saved preferences.");
            return Ok(Some(disabled.clone()));
        }

        ctx.info("Choose the components you want to install.");
        match selector::run(manifest, disabled, version)? {
            Some(selected) => {
                prefs::save(prefs_path, &selected, manifest)
                    .context("could not save component preferences")?;
                ctx.ok(&format!("Selection saved to {}", prefs_path.display()));
                Ok(Some(selected))
            }
            None => {
                ctx.warn("Installation cancelled.");
                Ok(None)
            }
        }
    } else if has_flags {
        ctx.info("Using the selection from the command line.");
        Ok(Some(disabled.clone()))
    } else {
        ctx.warn("No interactive terminal detected; using saved preferences.");
        ctx.warn("Pass --exclude/--only to choose components non-interactively.");
        Ok(Some(disabled.clone()))
    }
}

pub(crate) fn validate_manifest(root: &Path, manifest: &Manifest) -> Result<()> {
    for component in manifest.components() {
        for relative in &component.paths {
            if !root.join(relative).exists() {
                bail!(
                    "invalid component manifest: {}: path does not exist: {relative}",
                    component.id
                );
            }
        }
    }

    for warning in manifest.validate(root) {
        if warning.contains("path does not exist") {
            bail!("invalid component manifest: {warning}");
        }
        ui::warn(&warning);
    }
    Ok(())
}

fn preflight(ctx: &Ctx) -> Result<()> {
    // The shell installer relies on these tools; keep the same guard so a
    // broken environment fails before anything is changed.
    for command in ["awk", "grep", "sed", "cut", "sort", "mktemp", "head"] {
        if process::which(command).is_none() {
            bail!("missing required command: {command}");
        }
    }

    if ctx.dry_run {
        ctx.info("Dry run: sudo and package changes are skipped.");
        return Ok(());
    }

    authenticate_sudo(ctx)
}

/// Ask for the sudo password once and keep the timestamp alive while long
/// package installations run.
pub(crate) fn authenticate_sudo(ctx: &Ctx) -> Result<()> {
    repair_broken_sudoers(ctx)?;

    let status = Command::new("sudo")
        .arg("-v")
        .status()
        .context("could not run sudo")?;
    if !status.success() {
        bail!("sudo authentication failed");
    }

    thread::spawn(|| loop {
        thread::sleep(Duration::from_secs(60));
        let _ = Command::new("sudo")
            .args(["-n", "true"])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    });

    Ok(())
}

/// Remove the rule this project owns when it stops sudo from parsing, so a
/// bad rule from an older release does not leave every sudo call broken.
///
/// sudo cannot run while the configuration is broken, so the removal goes
/// through pkexec (or su when pkexec is not installed).
fn repair_broken_sudoers(ctx: &Ctx) -> Result<()> {
    let Some(path) = broken_sudoers_file() else {
        return Ok(());
    };
    if path != BATTERY_RULE_PATH {
        bail!("sudo cannot parse {path}; fix it with visudo and run Mixtap3 again");
    }

    ctx.warn(&format!(
        "sudo is disabled by the old battery rule in {path}; removing it..."
    ));
    remove_file_as_root(&path)?;

    if let Some(path) = broken_sudoers_file() {
        bail!("sudo is still broken by {path}; fix it with visudo and run Mixtap3 again");
    }
    ctx.ok("The broken battery rule was removed; sudo works again.");
    Ok(())
}

/// The sudoers file sudo cannot parse, if it fails on a syntax error instead
/// of on a missing password. sudo reports the file as
/// `path:line:column: message`.
fn broken_sudoers_file() -> Option<String> {
    let output = Command::new("sudo").args(["-n", "-l"]).output().ok()?;
    if output.status.success() {
        return None;
    }
    sudoers_error_path(&String::from_utf8_lossy(&output.stderr))
}

/// Pick the sudoers path out of sudo's error output. Lines that do not start
/// with a path, such as `sudo: a password is required`, mean the
/// configuration itself is fine.
fn sudoers_error_path(stderr: &str) -> Option<String> {
    stderr.lines().find_map(|line| {
        let path = line.trim().split(':').next()?;
        path.starts_with("/etc/sudoers").then(|| path.to_string())
    })
}

/// Remove a root-owned file without sudo, which cannot run while the
/// configuration is broken.
fn remove_file_as_root(path: &str) -> Result<()> {
    let rm = process::which("rm").unwrap_or_else(|| PathBuf::from("/usr/bin/rm"));

    if let Some(pkexec) = process::which("pkexec") {
        let status = Command::new(pkexec)
            .arg(&rm)
            .args(["-f", path])
            .status()
            .context("could not run pkexec")?;
        if status.success() {
            return Ok(());
        }
        bail!("could not remove {path}; run: sudo visudo -f {path}");
    }

    if process::which("su").is_some() {
        let status = Command::new("su")
            .args(["-c", &format!("{} -f {path}", rm.display())])
            .status()
            .context("could not run su")?;
        if status.success() {
            return Ok(());
        }
    }

    bail!("could not remove {path}; run as root: rm -f {path}");
}

fn resolve_aur_helper(ctx: &Ctx, args: &InstallArgs) -> Result<String> {
    if let Some(helper) = &args.aur_helper {
        if ctx.dry_run {
            println!("[dry-run] would save AUR helper: {helper}");
        } else {
            aur::set(helper).context("could not save the AUR helper")?;
            ctx.info(&format!("AUR helper set to {helper}."));
        }
        return Ok(helper.clone());
    }

    if env::var_os("MIXTAP3_AUR_HELPER").is_some() {
        let helper = aur::current()?;
        ctx.info(&format!(
            "Using AUR helper from MIXTAP3_AUR_HELPER: {helper}."
        ));
        return Ok(helper);
    }

    if aur::path()?.is_file() {
        let helper = aur::current()?;
        ctx.info(&format!("Using saved AUR helper: {helper}."));
        return Ok(helper);
    }

    if args.no_packages || args.selection.no_input || !selector::available() {
        let helper = aur::current()?;
        if !ctx.dry_run {
            aur::set(&helper).context("could not save the AUR helper")?;
        }
        ctx.info(&format!("Using default AUR helper: {helper}."));
        return Ok(helper);
    }

    println!("\n  AUR helper\n  1) yay\n  2) paru");
    print!("  Choose [1/2] (default: 1): ");
    std::io::stdout()
        .flush()
        .context("could not flush stdout")?;
    let mut choice = String::new();
    std::io::stdin()
        .read_line(&mut choice)
        .context("could not read the AUR helper choice")?;
    let helper = match choice.trim() {
        "2" | "paru" | "PARU" => "paru",
        "1" | "yay" | "YAY" | "" => "yay",
        other => {
            ctx.warn(&format!("Invalid choice {other:?}; using yay."));
            "yay"
        }
    };

    if ctx.dry_run {
        println!("[dry-run] would save AUR helper: {helper}");
    } else {
        aur::set(helper).context("could not save the AUR helper")?;
        ctx.info(&format!("AUR helper set to {helper}."));
    }
    Ok(helper.to_string())
}

fn install_packages(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
    args: &InstallArgs,
    helper: &str,
) {
    if args.no_packages {
        ctx.warn("Skipping AUR helper and package installation (--no-packages).");
        return;
    }

    ctx.info(&format!("Installing {helper} (AUR helper)..."));
    if ctx.dry_run {
        println!("[dry-run] would install {helper} if it is missing");
    } else if !aur::installed(helper) {
        if !ctx.run(
            "sudo",
            &strs([
                "pacman",
                "-S",
                "--needed",
                "--noconfirm",
                "git",
                "base-devel",
            ]),
        ) {
            ctx.warn("Could not install git and base-devel.");
        }
        match temp_dir("mixtap3-aur") {
            Ok(temp) => {
                let destination = temp.path().join(helper);
                let destination_string = destination.to_string_lossy().to_string();
                let url = format!("https://aur.archlinux.org/{helper}.git");
                let cloned = ctx.run(
                    "git",
                    &strs(["clone", url.as_str(), destination_string.as_str()]),
                );
                if cloned && ctx.run_in("makepkg", &strs(["-si", "--noconfirm"]), &destination) {
                    ctx.ok(&format!("{helper} installed."));
                } else {
                    ctx.warn(&format!(
                        "Could not install {helper}; AUR packages will be skipped."
                    ));
                }
            }
            Err(error) => ctx.warn(&format!(
                "Could not create a temporary directory: {error:#}"
            )),
        }
    } else {
        ctx.ok(&format!("{helper} is already installed, skipping."));
    }

    let disabled_packages = manifest.disabled_packages(disabled);
    ctx.info("Installing dependencies from official repositories...");
    let dependencies = filtered_packages(&ctx.root.join(repo::PACKAGES_REL), &disabled_packages);
    if dependencies.is_empty() {
        ctx.warn("No official packages selected.");
    } else {
        let mut command = strs(["pacman", "-S", "--needed", "--noconfirm"]);
        command.extend(dependencies.iter().cloned());
        if ctx.run("sudo", &command) {
            ctx.ok("Official dependencies processed.");
        } else {
            ctx.warn("Some official packages could not be installed (check the messages above).");
        }
    }

    ctx.info(&format!("Installing AUR dependencies with {helper}..."));
    let aur_dependencies =
        filtered_packages(&ctx.root.join(repo::PACKAGES_AUR_REL), &disabled_packages);
    if aur_dependencies.is_empty() {
        ctx.warn("No AUR packages selected.");
    } else if ctx.dry_run || aur::installed(helper) {
        let mut command = strs(["-S", "--needed", "--noconfirm"]);
        command.extend(aur_dependencies.iter().cloned());
        if ctx.run(helper, &command) {
            ctx.ok("AUR dependencies processed.");
        } else {
            ctx.warn("Some AUR packages could not be installed (check the messages above).");
        }
    } else {
        ctx.warn(&format!(
            "{helper} is not installed; skipping AUR dependencies."
        ));
    }
}

pub(crate) fn configure_ddc(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) {
    if !enabled(manifest, disabled, "ddc") {
        ctx.info("Skipping DDC/CI support (ddc component disabled).");
        return;
    }

    ctx.info("Configuring DDC/CI brightness support for external monitors...");
    if ctx.dry_run {
        println!(
            "[dry-run] would load i2c-dev and add {} to the i2c group",
            ctx.user
        );
        return;
    }

    if ctx.write_root_file("/etc/modules-load.d/i2c-dev.conf", "i2c-dev\n", "0644") {
        ctx.ok("i2c-dev will be loaded on boot.");
    } else {
        ctx.warn("Could not write /etc/modules-load.d/i2c-dev.conf.");
    }

    if ctx.chroot {
        ctx.info("i2c-dev will load on the first boot.");
    } else if ctx.run("sudo", &strs(["modprobe", "i2c-dev"])) {
        ctx.ok("i2c-dev loaded.");
    } else {
        ctx.warn("Could not load i2c-dev now; it will load after the reboot.");
    }

    ensure_i2c_group(ctx);
}

/// Add the user to the i2c group, which OpenRGB (motherboard SMBus
/// devices) and DDC/CI monitors need. Shared by the ddc and hwcontrol
/// components.
fn ensure_i2c_group(ctx: &Ctx) {
    if user_in_group("i2c") {
        ctx.ok(&format!("User {} is already in the i2c group.", ctx.user));
    } else {
        let group_added = ctx.run("sudo", &strs(["groupadd", "-f", "i2c"]));
        let user_added =
            group_added && ctx.run("sudo", &strs(["usermod", "-aG", "i2c", ctx.user.as_str()]));
        if user_added {
            ctx.ok(&format!(
                "User {} added to the i2c group (takes effect after logging out or rebooting).",
                ctx.user
            ));
        } else {
            ctx.warn(&format!("Could not add {} to the i2c group.", ctx.user));
        }
    }
}

pub(crate) fn configure_battery(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
    no_packages: bool,
    helper: &str,
) {
    if !enabled(manifest, disabled, "battery") {
        ctx.info("Skipping battery management (battery component disabled).");
        return;
    }

    let vendor = fs::read_to_string("/sys/class/dmi/id/sys_vendor")
        .unwrap_or_default()
        .trim()
        .to_string();
    let chassis = fs::read_to_string("/sys/class/dmi/id/chassis_type")
        .unwrap_or_default()
        .trim()
        .to_string();
    let laptop = matches!(
        chassis.as_str(),
        "8" | "9" | "10" | "14" | "30" | "31" | "32"
    ) || Path::new("/sys/class/power_supply/BAT0").exists()
        || Path::new("/sys/class/power_supply/BAT1").exists()
        || Path::new("/sys/class/power_supply/BAT").exists();

    if !laptop {
        ctx.info("No laptop battery detected, skipping battery management.");
        return;
    }

    let vendor_name = if vendor.is_empty() {
        "Generic".to_string()
    } else {
        vendor.clone()
    };
    ctx.info(&format!(
        "Laptop hardware detected ({vendor_name}). Configuring battery management..."
    ));

    if ctx.dry_run {
        println!("[dry-run] would configure battery management for {vendor_name}");
        return;
    }

    if no_packages {
        ctx.warn("Skipping vendor battery packages (--no-packages).");
    } else {
        let lower = vendor.to_lowercase();
        if lower.contains("acer") {
            ctx.info("Acer laptop detected. Installing linux-headers and acer-wmi-battery-dkms...");
            if !ctx.run(
                "sudo",
                &strs(["pacman", "-S", "--needed", "--noconfirm", "linux-headers"]),
            ) {
                ctx.warn("Could not install linux-headers.");
            }
            if !ctx.run(
                helper,
                &strs(["-S", "--needed", "--noconfirm", "acer-wmi-battery-dkms"]),
            ) {
                ctx.warn("Could not install acer-wmi-battery-dkms.");
            }
        }
        if lower.contains("dell") {
            ctx.info(
                "Dell laptop detected. Installing libsmbios for battery management support...",
            );
            if !ctx.run(
                "sudo",
                &strs(["pacman", "-S", "--needed", "--noconfirm", "libsmbios"]),
            ) {
                ctx.warn("Could not install libsmbios.");
            }
        }
    }

    ctx.info("Installing the battery charge limit helper...");
    let script = ctx
        .root
        .join("config/quickshell/Scripts/system/toggle_battery_limit.sh");
    let installed = match fs::read_to_string(&script) {
        Ok(contents) => ctx.write_root_file(BATTERY_HELPER_PATH, &contents, "0755"),
        Err(error) => {
            ctx.warn(&format!("Could not read {}: {error}", script.display()));
            false
        }
    };
    if !installed {
        ctx.warn("Could not install the battery helper, skipping the sudoers rule.");
        return;
    }

    ctx.info("Configuring sudoers for battery charge limit script...");
    let rule = battery_sudoers_rule(&ctx.user);
    if ctx.write_root_file(BATTERY_RULE_PATH, &rule, "0440") {
        ctx.ok("Battery charge limit support and sudoers configured.");
    } else {
        ctx.warn("Could not configure the battery sudoers rule.");
    }
}

/// Build the sudoers rule that lets the battery helper run without a
/// password. The path is the fixed, root-owned copy rather than one inside
/// the home directory, so the rule cannot be turned into root access.
fn battery_sudoers_rule(user: &str) -> String {
    format!("{user} ALL=(ALL) NOPASSWD: {BATTERY_HELPER_PATH}\n")
}

/// User unit that re-applies the saved RGB settings at login. Fan
/// settings need no unit: the CoolerControl daemon persists them.
const HWCONTROL_USER_UNIT: &str = "mixtap3-hwcontrol.service";

/// Long-running OpenRGB SDK server. A plain `openrgb` invocation
/// re-detects every device (~20 s here); with the server up, commands
/// autoconnect to it and answer in milliseconds.
const OPENRGB_SERVER_UNIT: &str = "mixtap3-openrgb-server.service";

/// Build the user unit that runs `hwcontrol.py apply` at login.
fn hwcontrol_user_unit(helper_path: &Path) -> String {
    format!(
        "[Unit]\n\
         Description=Mixtap3 hwcontrol: re-apply saved RGB settings\n\
         After=default.target {OPENRGB_SERVER_UNIT}\n\
         Requires={OPENRGB_SERVER_UNIT}\n\
         \n\
         [Service]\n\
         Type=oneshot\n\
         ExecStart=/usr/bin/python3 {} apply\n\
         \n\
         [Install]\n\
         WantedBy=default.target\n",
        helper_path.display()
    )
}

/// Build the user unit that keeps the OpenRGB SDK server running.
fn hwcontrol_server_unit() -> &'static str {
    "[Unit]\n\
     Description=Mixtap3 hwcontrol: OpenRGB SDK server (fast RGB commands)\n\
     After=default.target\n\
     \n\
     [Service]\n\
     Type=simple\n\
     ExecStart=/usr/bin/openrgb --server\n\
     Restart=on-failure\n\
     \n\
     [Install]\n\
     WantedBy=default.target\n"
}

/// True when a motherboard SuperIO hwmon chip with a PWM channel is
/// already visible (in-tree driver loaded), so fans need no DKMS driver.
fn has_motherboard_fan_hwmon() -> bool {
    let Ok(entries) = fs::read_dir("/sys/class/hwmon") else {
        return false;
    };
    for entry in entries.flatten() {
        let dir = entry.path();
        let Ok(name) = fs::read_to_string(dir.join("name")) else {
            continue;
        };
        let name = name.trim();
        let superio = name.starts_with("nct")
            || matches!(
                name,
                "it87" | "it8665" | "it8692" | "w83627hf" | "w83687thf"
            );
        if superio && dir.join("pwm1").exists() {
            return true;
        }
    }
    false
}

pub(crate) fn configure_hwcontrol(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
    no_packages: bool,
    helper: &str,
) {
    if !enabled(manifest, disabled, "hwcontrol") {
        ctx.info("Skipping RGB & fan control (hwcontrol component disabled).");
        return;
    }

    ctx.info("Configuring RGB lighting and fan control (hwcontrol)...");
    if ctx.dry_run {
        println!(
            "[dry-run] would enable coolercontrold, add {} to the i2c group, load the SuperIO fan driver if needed and install the {} user service",
            ctx.user, HWCONTROL_USER_UNIT
        );
        return;
    }

    // OpenRGB reaches motherboard SMBus RGB chips and DDC/CI over /dev/i2c-*.
    ensure_i2c_group(ctx);
    if !ctx.write_root_file("/etc/modules-load.d/i2c-dev.conf", "i2c-dev\n", "0644") {
        ctx.warn("Could not write /etc/modules-load.d/i2c-dev.conf.");
    }
    if !ctx.chroot {
        let _ = ctx.run("sudo", &strs(["modprobe", "i2c-dev"]));
    }

    // Fans go through the CoolerControl daemon (root service, persists
    // settings on its own, also covers GPU and USB AIO devices).
    if ctx.chroot {
        if !ctx.run(
            "sudo",
            &strs(["systemctl", "enable", "coolercontrold.service"]),
        ) {
            ctx.warn("Could not enable coolercontrold.service. Run: sudo systemctl enable --now coolercontrold.service");
        }
    } else if !ctx.run(
        "sudo",
        &strs(["systemctl", "enable", "--now", "coolercontrold.service"]),
    ) {
        ctx.warn("Could not enable coolercontrold.service. Run: sudo systemctl enable --now coolercontrold.service");
    }

    // Many AM5 boards (Nuvoton NCT6687 family) have no in-tree driver:
    // probe with the daemon first, then fall back to the DKMS driver.
    if has_motherboard_fan_hwmon() {
        ctx.ok("Motherboard fan controller already visible to hwmon.");
    } else {
        ctx.info("No motherboard fan controller detected yet, probing SuperIO drivers...");
        if process::which("coolercontrold").is_some() {
            let _ = ctx.run("sudo", &strs(["coolercontrold", "detect", "--load"]));
        }
        if has_motherboard_fan_hwmon() {
            ctx.ok("Motherboard fan controller detected.");
        } else if no_packages {
            ctx.warn(
                "Skipping the NCT6687 DKMS driver (--no-packages). Fans on NCT6687 boards need it: install nct6687d-dkms-git from the AUR and run `sudo modprobe nct6687`.",
            );
        } else {
            ctx.info("Installing the NCT6687 DKMS driver (nct6687d-dkms-git)...");
            if ctx.run(
                helper,
                &strs(["-S", "--needed", "--noconfirm", "nct6687d-dkms-git"]),
            ) {
                // The in-kernel nct6683 also binds this chip and wins at
                // boot when sensors-detect configures it; keep it out.
                ctx.write_root_file(
                    "/etc/modprobe.d/mixtap3-nct6683.conf",
                    "blacklist nct6683\n",
                    "0644",
                );
                if ctx.write_root_file(
                    "/etc/modules-load.d/mixtap3-nct6687.conf",
                    "nct6687\n",
                    "0644",
                ) {
                    ctx.ok("nct6687 will be loaded on boot.");
                }
                let _ = ctx.run("sudo", &strs(["modprobe", "-r", "nct6683"]));
                if ctx.chroot {
                    ctx.info("nct6687 will load on the first boot.");
                } else if ctx.run("sudo", &strs(["modprobe", "nct6687"])) {
                    ctx.ok("nct6687 loaded; motherboard fans are now detected.");
                } else {
                    ctx.warn(
                        "Could not load nct6687 now (Secure Boot may need the DKMS MOK key enrolled); it will load after a reboot.",
                    );
                }
            } else {
                ctx.warn(
                    "Could not install nct6687d-dkms-git. Install it manually (`yay -S nct6687d-dkms-git`) if your board uses an NCT6687 SuperIO chip; see https://docs.coolercontrol.org/devices/motherboards.html",
                );
            }
        }
    }

    // Keep an OpenRGB server running so panel commands are instant,
    // and re-apply the saved RGB state at every login.
    let helper_path = ctx
        .home
        .join(".config/quickshell/Scripts/system/hwcontrol.py");
    let unit_dir = ctx.home.join(".config/systemd/user");
    let unit_path = unit_dir.join(HWCONTROL_USER_UNIT);
    let server_unit_path = unit_dir.join(OPENRGB_SERVER_UNIT);
    let unit_ok = fs::create_dir_all(&unit_dir).is_ok()
        && fs::write(&server_unit_path, hwcontrol_server_unit()).is_ok()
        && fs::write(&unit_path, hwcontrol_user_unit(&helper_path)).is_ok();
    if !unit_ok {
        ctx.warn(
            "Could not install the hwcontrol user units. RGB settings will not be re-applied at login.",
        );
    } else if ctx.chroot {
        ctx.info("The OpenRGB server and RGB apply services will be enabled on the first boot.");
    } else {
        let _ = ctx.run("systemctl", &strs(["--user", "daemon-reload"]));
        let server_ok = ctx.run(
            "systemctl",
            &strs(["--user", "enable", "--now", OPENRGB_SERVER_UNIT]),
        );
        if !server_ok {
            ctx.warn(&format!(
                "Could not enable {OPENRGB_SERVER_UNIT}. Run: systemctl --user enable --now {OPENRGB_SERVER_UNIT}"
            ));
        }
        if ctx.run(
            "systemctl",
            &strs(["--user", "enable", HWCONTROL_USER_UNIT]),
        ) {
            ctx.ok(
                "OpenRGB server running; RGB commands are instant and settings re-apply at login.",
            );
        } else {
            ctx.warn(&format!(
                "Could not enable {HWCONTROL_USER_UNIT}. Run: systemctl --user enable --now {HWCONTROL_USER_UNIT}"
            ));
        }
    }
}

/// System unit that turns the Tuya lights off at poweroff, reboot and halt.
const TUYA_SHUTDOWN_UNIT: &str = "mixtap3-tuya-shutdown.service";
const TUYA_SHUTDOWN_UNIT_PATH: &str = "/etc/systemd/system/mixtap3-tuya-shutdown.service";

/// Where the Tuya login helper keeps its Python environment with the
/// device sharing SDK (the SDK is not packaged for Arch).
const TUYA_SDK_VENV: &str = ".local/share/mixtap3/tuya-sdk";

/// Build the system unit that runs `mixtap3_tuya.py shutdown-hook` when
/// the machine stops. It is a oneshot that stays active, so systemd runs
/// ExecStop at shutdown; ordering after the network keeps the network up
/// until the lights are off. `%h` in a system unit is root's home, not the
/// User= home, so the helper path is written out in full. The path is
/// double-quoted for systemd, so a home with spaces still works. The unit
/// is ordered after D-Bus as well, so `systemctl` can still reach the bus
/// while ExecStop runs.
fn tuya_shutdown_unit(user: &str, helper_path: &Path) -> String {
    format!(
        "[Unit]\n\
         Description=Mixtap3: turn the Tuya lights off at shutdown\n\
         Wants=network-online.target\n\
         After=network-online.target NetworkManager.service dbus.service dbus.socket\n\
         \n\
         [Service]\n\
         Type=oneshot\n\
         RemainAfterExit=yes\n\
         User={user}\n\
         ExecStart=/bin/true\n\
         ExecStop=/usr/bin/python3 \"{}\" shutdown-hook\n\
         TimeoutStopSec=15\n\
         \n\
         [Install]\n\
         WantedBy=multi-user.target\n",
        systemd_quote(&helper_path.display().to_string())
    )
}

/// Escape a string for use inside double quotes in a systemd unit.
fn systemd_quote(value: &str) -> String {
    value
        .replace('\\', "\\\\")
        .replace('"', "\\\"")
        .replace('%', "%%")
}

/// True when the venv exists but its interpreter no longer runs (for
/// example after a Python upgrade), so it has to be recreated.
fn tuya_venv_broken(venv: &Path) -> bool {
    venv.is_dir()
        && !Command::new(venv.join("bin/python"))
            .args(["-c", "pass"])
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|status| status.success())
            .unwrap_or(false)
}

/// The commands that create or refresh the SDK virtual environment;
/// `clear` rebuilds a broken one.
fn tuya_venv_commands(venv: &Path, clear: bool) -> Vec<(String, Vec<String>)> {
    let venv_arg = venv.display().to_string();
    let mut create = strs(["-m", "venv"]);
    if clear {
        create.push("--clear".to_string());
    }
    create.push("--system-site-packages".to_string());
    create.push(venv_arg.clone());
    vec![
        ("python3".to_string(), create),
        (
            format!("{venv_arg}/bin/pip"),
            strs([
                "install",
                "--upgrade",
                "--disable-pip-version-check",
                "tuya-device-sharing-sdk",
                "qrcode",
            ]),
        ),
    ]
}

/// Tuya devices: the login environment and the lights-off-at-shutdown
/// unit. Everything here is optional, so failures only warn.
pub(crate) fn configure_tuya(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
    no_packages: bool,
) {
    if !enabled(manifest, disabled, "tuya") {
        if Path::new(TUYA_SHUTDOWN_UNIT_PATH).exists() {
            ctx.info("Removing the Tuya shutdown service (tuya component disabled).");
            if !ctx.chroot {
                let _ = ctx.run(
                    "sudo",
                    &strs(["systemctl", "disable", "--now", TUYA_SHUTDOWN_UNIT]),
                );
            } else {
                let _ = ctx.run("sudo", &strs(["systemctl", "disable", TUYA_SHUTDOWN_UNIT]));
            }
            if ctx.run("sudo", &strs(["rm", "-f", TUYA_SHUTDOWN_UNIT_PATH])) {
                let _ = ctx.run("sudo", &strs(["systemctl", "daemon-reload"]));
            } else {
                ctx.warn("Could not remove the Tuya shutdown service.");
            }
        }
        return;
    }

    ctx.info("Configuring Tuya devices (login environment, lights off at shutdown)...");

    if no_packages {
        ctx.info("Skipping the Tuya login environment (--no-packages); the shell sets it up on first use.");
    } else {
        let venv = ctx.home.join(TUYA_SDK_VENV);
        let mut ok = true;
        for (program, args) in tuya_venv_commands(&venv, tuya_venv_broken(&venv)) {
            if !ctx.run(&program, &args) {
                ok = false;
                break;
            }
        }
        if ok {
            ctx.ok("Tuya login environment ready.");
        } else {
            ctx.warn("Could not prepare the Tuya login environment; the shell will retry when you log in to Smart Life.");
        }
    }

    let helper_path = ctx
        .home
        .join(".config/quickshell/Scripts/tuya/mixtap3_tuya.py");
    let unit = tuya_shutdown_unit(&ctx.user, &helper_path);
    if !ctx.write_root_file(TUYA_SHUTDOWN_UNIT_PATH, &unit, "0644") {
        ctx.warn(
            "Could not install the Tuya shutdown service. Lights will not turn off at shutdown.",
        );
        return;
    }
    let _ = ctx.run("sudo", &strs(["systemctl", "daemon-reload"]));
    let enable: &[&str] = if ctx.chroot {
        &["systemctl", "enable", TUYA_SHUTDOWN_UNIT]
    } else {
        &["systemctl", "enable", "--now", TUYA_SHUTDOWN_UNIT]
    };
    let enable: Vec<String> = enable.iter().map(|part| part.to_string()).collect();
    if ctx.run("sudo", &enable) {
        ctx.ok("Tuya lights will turn off at shutdown.");
    } else {
        ctx.warn(&format!(
            "Could not enable {TUYA_SHUTDOWN_UNIT}. Run: sudo systemctl enable --now {TUYA_SHUTDOWN_UNIT}"
        ));
    }
}

fn backup_dotfiles(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) -> Result<()> {
    ctx.info(&format!(
        "Backing up existing dotfiles to {} ...",
        ctx.backup_dir.display()
    ));
    if !ctx.dry_run {
        fs::create_dir_all(&ctx.backup_dir)
            .with_context(|| format!("could not create {}", ctx.backup_dir.display()))?;
    }

    backup_enabled_paths(ctx, manifest, disabled)?;
    ctx.ok("Enabled component files backed up.");
    Ok(())
}

pub(crate) fn backup_enabled_paths(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
) -> Result<()> {
    for relative in enabled_paths(manifest, disabled) {
        let Some(destination) = destination_for(&ctx.home, &relative) else {
            continue;
        };
        let Some(backup) = backup_for(&ctx.backup_dir, &relative) else {
            continue;
        };
        if !destination.exists() {
            continue;
        }

        if ctx.dry_run {
            println!(
                "[dry-run] would back up {} -> {}",
                destination.display(),
                backup.display()
            );
        } else {
            if let Some(parent) = backup.parent() {
                fs::create_dir_all(parent)
                    .with_context(|| format!("could not create {}", parent.display()))?;
            }
            let destination_string = destination.to_string_lossy().to_string();
            let backup_string = backup.to_string_lossy().to_string();
            ctx.run_checked(
                "cp",
                &strs(["-a", destination_string.as_str(), backup_string.as_str()]),
            )?;
        }
    }

    Ok(())
}

fn copy_dotfiles(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) -> Result<()> {
    ctx.info("Copying enabled components to ~/.config and ~/ ...");
    copy_enabled_paths(ctx, manifest, disabled)?;
    ctx.ok("Enabled component files copied.");
    Ok(())
}

pub(crate) fn copy_enabled_paths(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
) -> Result<()> {
    for relative in enabled_paths(manifest, disabled) {
        let source = ctx.root.join(&relative);
        if relative.starts_with("config/") {
            if ctx.dry_run {
                println!(
                    "[dry-run] would copy {} -> {}/.config/",
                    relative,
                    ctx.home.display()
                );
            } else {
                let config_dir = ctx.home.join(".config");
                fs::create_dir_all(&config_dir)
                    .with_context(|| format!("could not create {}", config_dir.display()))?;
                let source_string = source.to_string_lossy().to_string();
                let config_string = config_dir.to_string_lossy().to_string();
                ctx.run_checked(
                    "cp",
                    &strs(["-a", source_string.as_str(), config_string.as_str()]),
                )?;
            }
        } else if relative.starts_with("home/") {
            if ctx.dry_run {
                println!(
                    "[dry-run] would copy {} -> {}/",
                    relative,
                    ctx.home.display()
                );
            } else {
                let source_string = source.to_string_lossy().to_string();
                let home_string = ctx.home.to_string_lossy().to_string();
                ctx.run_checked(
                    "cp",
                    &strs(["-a", source_string.as_str(), home_string.as_str()]),
                )?;
            }
        }
    }
    Ok(())
}

const WALLPAPERS_BASE_URL: &str =
    "https://github.com/ilyamiro/shell-wallpapers/releases/latest/download";
const IMAGE_EXTENSIONS: [&str; 5] = ["jpg", "jpeg", "png", "webp", "gif"];

fn is_image(path: &Path) -> bool {
    path.extension()
        .and_then(|extension| extension.to_str())
        .is_some_and(|extension| {
            IMAGE_EXTENSIONS
                .iter()
                .any(|known| extension.eq_ignore_ascii_case(known))
        })
}

fn collect_images(dir: &Path, found: &mut Vec<PathBuf>) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            collect_images(&path, found);
        } else if is_image(&path) {
            found.push(path);
        }
    }
}

/// Preload `~/Pictures/Wallpapers` with the shell-wallpapers collection.
///
/// The collection is downloaded from its latest GitHub release and checked
/// against the published SHA256SUMS. A directory that already holds images is
/// never touched, existing files are never overwritten, and any failure only
/// warns: wallpapers are optional.
fn install_wallpapers(ctx: &Ctx) {
    if env::var("MIXTAP3_NO_WALLPAPERS").is_ok_and(|value| !value.is_empty() && value != "0") {
        ctx.info("Skipping bundled wallpapers (MIXTAP3_NO_WALLPAPERS).");
        return;
    }

    let wallpaper_dir = ctx.home.join("Pictures/Wallpapers");
    let mut existing = Vec::new();
    collect_images(&wallpaper_dir, &mut existing);
    if !existing.is_empty() {
        ctx.info("Wallpapers folder already has images, leaving it untouched.");
        return;
    }

    let base_url = env::var("MIXTAP3_WALLPAPERS_URL")
        .ok()
        .filter(|value| !value.is_empty())
        .unwrap_or_else(|| WALLPAPERS_BASE_URL.to_string());

    ctx.info("Downloading the wallpaper collection (about 180 MB)...");
    if ctx.dry_run {
        println!(
            "[dry-run] would download {base_url}/wallpapers.tar.gz into {}",
            wallpaper_dir.display()
        );
        return;
    }

    if install_wallpapers_from(ctx, &wallpaper_dir, &base_url) {
        ctx.ok("Wallpapers installed in ~/Pictures/Wallpapers.");
    } else {
        ctx.warn("Could not install the wallpapers; add your own to ~/Pictures/Wallpapers.");
    }
}

fn install_wallpapers_from(ctx: &Ctx, wallpaper_dir: &Path, base_url: &str) -> bool {
    if fs::create_dir_all(wallpaper_dir).is_err() {
        return false;
    }
    // The scratch space sits next to the wallpapers folder, not inside it, so an
    // interrupted run never leaves images behind that look like user files.
    let Some(parent) = wallpaper_dir.parent() else {
        return false;
    };
    let Ok(temp) = temp_dir_in(parent, ".mixtap3-wallpapers") else {
        return false;
    };
    let work = temp.path();

    for name in ["SHA256SUMS", "wallpapers.tar.gz"] {
        let target = work.join(name).to_string_lossy().to_string();
        let url = format!("{base_url}/{name}");
        if !ctx.run(
            "curl",
            &strs([
                "-fL",
                "--progress-bar",
                "--retry",
                "3",
                "--connect-timeout",
                "15",
                "-o",
                target.as_str(),
                url.as_str(),
            ]),
        ) {
            return false;
        }
    }

    if !ctx.run_in(
        "sha256sum",
        &strs(["--check", "--ignore-missing", "--status", "SHA256SUMS"]),
        work,
    ) {
        ctx.warn("Wallpaper checksum mismatch; discarding the download.");
        return false;
    }

    let extract = work.join("extract");
    if fs::create_dir_all(&extract).is_err() {
        return false;
    }
    let archive = work.join("wallpapers.tar.gz").to_string_lossy().to_string();
    let extract_string = extract.to_string_lossy().to_string();
    if !ctx.run(
        "tar",
        &strs([
            "-xzf",
            archive.as_str(),
            "-C",
            extract_string.as_str(),
            "--no-same-owner",
        ]),
    ) {
        return false;
    }

    let mut images = Vec::new();
    collect_images(&extract, &mut images);
    if images.is_empty() {
        return false;
    }
    for image in images {
        let Some(name) = image.file_name() else {
            continue;
        };
        let destination = wallpaper_dir.join(name);
        if !destination.exists() {
            let _ = fs::rename(&image, &destination);
        }
    }
    true
}

fn configure_gtk(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) {
    if !enabled(manifest, disabled, "gtk") {
        ctx.info("Skipping GTK theme (gtk component disabled).");
        return;
    }

    let theme_dir = env::var_os("MIXTAP3_GTK_THEME_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| ctx.home.join(".themes/Material-Gnome"));
    let theme_url = env::var("MIXTAP3_GTK_THEME_URL").unwrap_or_else(|_| GTK_THEME_URL.to_string());

    ctx.info("Installing Material-Gnome theme...");
    if gtk_theme_valid(&theme_dir) {
        ctx.ok("Material-Gnome theme is ready.");
    } else if ctx.dry_run {
        println!(
            "[dry-run] would install Material-Gnome into {}",
            theme_dir.display()
        );
    } else if install_gtk_theme(ctx, &theme_dir, &theme_url) {
        ctx.ok("Material-Gnome theme is ready.");
    } else {
        ctx.warn("Could not install the Material-Gnome theme; GTK colors may not apply.");
    }

    ctx.info("Applying GTK theme...");
    let settings = ctx.home.join(".config/gtk-3.0/settings.ini");
    let Ok(content) = fs::read_to_string(&settings) else {
        ctx.warn("gtk-3.0/settings.ini not found, skipping gsettings.");
        return;
    };

    let schema = "org.gnome.desktop.interface";
    for (ini_key, gsettings_key) in [
        ("gtk-theme-name", "gtk-theme"),
        ("gtk-icon-theme-name", "icon-theme"),
        ("gtk-cursor-theme-name", "cursor-theme"),
        ("gtk-font-name", "font-name"),
    ] {
        if let Some(value) = ini_value(&content, ini_key) {
            if !value.is_empty() {
                let _ = ctx.gsettings(&strs(["set", schema, gsettings_key, &value]));
            }
        }
    }

    let color_scheme = ini_value(&content, "gtk-application-prefer-dark-theme")
        .filter(|value| value == "1")
        .map(|_| "prefer-dark")
        .unwrap_or("default");
    let _ = ctx.gsettings(&strs(["set", schema, "color-scheme", color_scheme]));
    ctx.ok("GTK theme applied via gsettings.");
}

pub(crate) fn install_gtk_theme(ctx: &Ctx, theme_dir: &Path, theme_url: &str) -> bool {
    let Some(parent) = theme_dir.parent() else {
        return false;
    };
    if fs::create_dir_all(parent).is_err() {
        return false;
    }

    let prefix = format!(
        "{}.tmp",
        theme_dir.file_name().unwrap_or_default().to_string_lossy()
    );
    let Ok(temp) = temp_dir_in(parent, &prefix) else {
        return false;
    };
    let clone_target = temp.path().join("theme");
    let clone_target_string = clone_target.to_string_lossy().to_string();
    if !ctx.run(
        "git",
        &strs([
            "clone",
            "--depth",
            "1",
            theme_url,
            clone_target_string.as_str(),
        ]),
    ) {
        return false;
    }

    // The old theme is moved aside instead of being deleted, so it can be
    // restored when the new one cannot be put in place.
    let backup = theme_dir.with_extension("mixtap3-old");
    if backup.exists() {
        let _ = fs::remove_dir_all(&backup);
    }
    let had_previous = theme_dir.exists();
    if had_previous && fs::rename(theme_dir, &backup).is_err() {
        // Without the backup there is no safe way to replace the theme.
        return false;
    }

    match fs::rename(&clone_target, theme_dir) {
        Ok(()) => {
            if had_previous {
                let _ = fs::remove_dir_all(&backup);
            }
            true
        }
        Err(_) => {
            if had_previous {
                let _ = fs::rename(&backup, theme_dir);
            }
            false
        }
    }
}

fn configure_sddm(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) -> Result<()> {
    if !enabled(manifest, disabled, "sddm") {
        ctx.info("Skipping SDDM theme (sddm component disabled).");
        return Ok(());
    }

    if ctx.dry_run {
        println!("[dry-run] would install the SDDM theme in {SDDM_THEME_DIR}");
        println!("[dry-run] would write /etc/sddm.conf");
        return Ok(());
    }

    ctx.info("Configuring SDDM theme...");
    let theme_dir = Path::new(SDDM_THEME_DIR);
    if !theme_dir.is_dir() {
        let created = ctx.run("sudo", &strs(["mkdir", "-p", "/usr/share/sddm/themes"]));
        if !created {
            ctx.warn("Could not create the SDDM themes directory.");
        }
        if created
            && ctx.run(
                "sudo",
                &strs([
                    "git",
                    "clone",
                    "--depth",
                    "1",
                    SDDM_THEME_URL,
                    SDDM_THEME_DIR,
                ]),
            )
        {
            ctx.ok("SDDM theme (mixtap3-sddm) installed.");
        } else if created {
            ctx.warn("Failed to clone SDDM theme.");
        }
    } else if theme_dir.join(".git").is_dir() {
        // The remote is set before the pull, so a failure here would make the
        // pull fetch from whatever remote was there before.
        let remote_set = ctx.run(
            "sudo",
            &strs([
                "git",
                "-C",
                SDDM_THEME_DIR,
                "remote",
                "set-url",
                "origin",
                SDDM_THEME_URL,
            ]),
        );
        if !remote_set {
            ctx.warn("Could not point the SDDM theme at its remote, skipping the update.");
        }
        if remote_set
            && ctx.run(
                "sudo",
                &strs(["git", "-C", SDDM_THEME_DIR, "pull", "--ff-only"]),
            )
        {
            ctx.ok("SDDM theme (mixtap3-sddm) updated.");
        } else if remote_set {
            ctx.ok("SDDM theme (mixtap3-sddm) already up to date.");
        }
    } else {
        ctx.run("sudo", &strs(["rm", "-rf", SDDM_THEME_DIR]));
        if ctx.run(
            "sudo",
            &strs([
                "git",
                "clone",
                "--depth",
                "1",
                SDDM_THEME_URL,
                SDDM_THEME_DIR,
            ]),
        ) {
            ctx.ok("SDDM theme (mixtap3-sddm) reinstalled.");
        } else {
            ctx.warn("Failed to clone SDDM theme.");
        }
    }

    if !theme_dir.join("theme.conf").is_file() {
        ctx.warn("SDDM theme files are missing; keeping the current /etc/sddm.conf.");
        return Ok(());
    }

    let repo_config = ctx.root.join("etc/sddm.conf");
    if !repo_config.is_file() {
        ctx.warn("etc/sddm.conf not found in repo, skipping SDDM config.");
        return Ok(());
    }

    let system_config = Path::new("/etc/sddm.conf");
    if system_config.is_file() {
        let backup = ctx.backup_dir.join("sddm.conf.bak");
        fs::copy(system_config, &backup)
            .with_context(|| format!("could not back up {}", system_config.display()))?;
        ctx.ok("Existing /etc/sddm.conf backed up.");
    }

    let repo_config_string = repo_config.to_string_lossy().to_string();
    // The file is written to a temporary path and moved into place, so a
    // failure in the middle does not leave the login manager with a
    // truncated configuration.
    let temporary = "/etc/.sddm.conf.mixtap3-new";
    let copied = ctx.run(
        "sudo",
        &strs(["cp", repo_config_string.as_str(), temporary]),
    );
    let moved = copied && ctx.run("sudo", &strs(["mv", "-f", temporary, "/etc/sddm.conf"]));

    if copied && !moved {
        let _ = Command::new("sudo")
            .args(["rm", "-f", temporary])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }

    if moved {
        ctx.ok("SDDM theme set to mixtap3-sddm.");
    } else {
        ctx.warn("Could not write /etc/sddm.conf.");
    }
    Ok(())
}

fn configure_dunst(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) {
    if !enabled(manifest, disabled, "dunst") {
        ctx.info("Skipping dunst configuration (dunst component disabled).");
        return;
    }

    if ctx.dry_run {
        println!("[dry-run] would mask dunst and disable its D-Bus activation");
        return;
    }

    if process::which("dunst").is_none() {
        ctx.ok("dunst is not installed, no conflicts.");
        return;
    }

    ctx.info("Disabling dunst (notifications are managed by QuickShell)...");
    if Command::new("killall")
        .arg("dunst")
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|status| status.success())
        .unwrap_or(false)
    {
        ctx.ok("Stopped running dunst process.");
    }

    if Command::new("systemctl")
        .args(["--user", "mask", "dunst.service"])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|status| status.success())
        .unwrap_or(false)
        || mask_user_unit(ctx, "dunst.service")
    {
        ctx.ok("dunst.service masked.");
    } else {
        ctx.warn("Could not mask dunst.service (may not exist as a systemd service).");
    }

    let dbus_service = Path::new("/usr/share/dbus-1/services/org.knopwob.dunst.service");
    let mut dbus_disabled = true;
    if dbus_service.is_file() {
        let dbus_string = dbus_service.to_string_lossy().to_string();
        let disabled_path = format!("{dbus_string}.disabled");
        if ctx.run(
            "sudo",
            &strs(["mv", dbus_string.as_str(), disabled_path.as_str()]),
        ) {
            ctx.ok("dunst D-Bus activation disabled.");
        } else {
            ctx.warn("Could not disable the dunst D-Bus activation.");
            dbus_disabled = false;
        }
    }

    // The summary is only printed when the activation file was really
    // moved, otherwise dunst keeps running and fights Quickshell for the
    // notification bus while the user is told it was disabled.
    if dbus_disabled {
        ctx.ok("dunst disabled - QuickShell will handle notifications.");
    } else {
        ctx.warn("dunst may still handle notifications.");
    }
}

/// Mask a user unit without a running user manager, as `systemctl --user
/// mask` would: a link to /dev/null in ~/.config/systemd/user.
pub(crate) fn mask_user_unit(ctx: &Ctx, unit: &str) -> bool {
    let dir = ctx.home.join(".config/systemd/user");
    let link = dir.join(unit);
    if fs::read_link(&link).is_ok_and(|target| target == Path::new("/dev/null")) {
        return true;
    }
    if link.exists() || fs::create_dir_all(&dir).is_err() {
        return false;
    }
    std::os::unix::fs::symlink("/dev/null", &link).is_ok()
}

pub(crate) fn configure_zsh(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) {
    if !enabled(manifest, disabled, "zsh") {
        ctx.info("Skipping zsh login shell (zsh component disabled).");
        return;
    }

    ctx.info("Setting zsh as the default shell...");
    if ensure_zsh_login_shell(ctx) {
        ctx.ok("zsh is the default shell.");
    } else {
        let zsh = process::which("zsh")
            .map(|path| path.to_string_lossy().to_string())
            .unwrap_or_else(|| "zsh".to_string());
        ctx.warn(&format!(
            "Could not set zsh as the default shell. Run: sudo chsh -s {zsh} {}",
            ctx.user
        ));
    }
}

fn ensure_zsh_login_shell(ctx: &Ctx) -> bool {
    let Some(zsh_path) = process::which("zsh") else {
        ctx.warn("zsh is not installed; skipping the login shell change.");
        return false;
    };

    let current = process::output("getent", &["passwd", ctx.user.as_str()])
        .and_then(|output| {
            String::from_utf8_lossy(&output.stdout)
                .lines()
                .next()
                .and_then(|line| line.split(':').nth(6).map(str::to_string))
        })
        .or_else(|| env::var("SHELL").ok())
        .unwrap_or_default();

    if Path::new(&current)
        .file_name()
        .map(|name| name == "zsh")
        .unwrap_or(false)
    {
        return true;
    }

    if ctx.dry_run {
        println!(
            "[dry-run] would run sudo chsh -s {} {}",
            zsh_path.display(),
            ctx.user
        );
        return true;
    }

    let zsh_string = zsh_path.to_string_lossy().to_string();
    ctx.run(
        "sudo",
        &strs(["chsh", "-s", zsh_string.as_str(), ctx.user.as_str()]),
    )
}

pub(crate) fn install_node(ctx: &Ctx) {
    ctx.info("Installing Node.js LTS with fnm...");
    let fnm_dir = env::var_os("FNM_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|| ctx.home.join(".local/share/fnm"));

    let script = "eval \"$(fnm env)\" && fnm install --lts && fnm use lts-latest";
    let status = Command::new("bash")
        .arg("-c")
        .arg(script)
        .env("FNM_DIR", &fnm_dir)
        .status();

    if !status.map(|status| status.success()).unwrap_or(false) {
        ctx.warn("Could not install Node.js LTS with fnm.");
        return;
    }

    let version = Command::new("bash")
        .arg("-c")
        .arg("eval \"$(fnm env)\" && node --version")
        .env("FNM_DIR", &fnm_dir)
        .output()
        .ok()
        .map(|output| String::from_utf8_lossy(&output.stdout).trim().to_string())
        .filter(|version| !version.is_empty())
        .unwrap_or_else(|| "restart your terminal to activate it".to_string());
    ctx.ok(&format!("Node.js LTS installed: {version}"));
}

pub(crate) fn configure_services(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) {
    if !enabled(manifest, disabled, "services") {
        ctx.info("Skipping system services (services component disabled).");
        return;
    }

    ctx.info("Checking and enabling system services (NetworkManager, bluetooth, power-profiles-daemon)...");
    for service in SERVICES {
        if ctx.chroot {
            // Nothing can be started in a chroot; the services start on boot.
            if service_enabled(service) {
                ctx.ok(&format!("{service} is already enabled."));
            } else if !ctx.run("sudo", &strs(["systemctl", "enable", service])) {
                ctx.warn(&format!("Failed to enable {service}."));
            }
            continue;
        }
        let enabled = service_enabled(service);
        let active = service_active(service);
        if !enabled || !active {
            ctx.info(&format!("Enabling and starting {service}..."));
            if !ctx.run("sudo", &strs(["systemctl", "enable", "--now", service])) {
                ctx.warn(&format!("Failed to enable {service}."));
            }
        } else {
            ctx.ok(&format!("{service} is already enabled and running."));
        }
    }
}

pub(crate) fn run_reloads(ctx: &Ctx, manifest: &Manifest, disabled: &BTreeSet<String>) {
    if ctx.chroot {
        return;
    }
    for component in manifest.components() {
        if component.core || disabled.contains(&component.id) || component.reload.is_empty() {
            continue;
        }

        if ctx.dry_run {
            println!("[dry-run] reload: {}", component.reload);
        } else {
            let _ = Command::new("bash")
                .arg("-c")
                .arg(&component.reload)
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
        }
    }
}

pub(crate) fn print_summary(manifest: &Manifest, disabled: &BTreeSet<String>) {
    let included = summary_groups(manifest, disabled, true);
    let skipped = summary_groups(manifest, disabled, false);
    let included_count: usize = included.iter().map(|(_, labels)| labels.len()).sum();
    let skipped_count: usize = skipped.iter().map(|(_, labels)| labels.len()).sum();

    if included_count == 0 {
        println!("  {}", ui::dim("Enabled (0): none"));
    } else {
        println!(
            "  {}",
            ui::green(&ui::bold(&format!("Enabled ({included_count}):")))
        );
        print_summary_groups(&included);
    }

    if skipped_count == 0 {
        println!("  {}", ui::dim("Skipped (0): none"));
    } else {
        println!(
            "  {}",
            ui::yellow(&ui::bold(&format!("Skipped ({skipped_count}):")))
        );
        print_summary_groups(&skipped);
        println!(
            "  {}",
            ui::dim("Skipped components keep their existing files.")
        );
    }
}

/// Group the labels of the enabled or skipped components by category,
/// preserving the manifest order.
fn summary_groups<'a>(
    manifest: &'a Manifest,
    disabled: &BTreeSet<String>,
    include_enabled: bool,
) -> Vec<(&'a str, Vec<&'a str>)> {
    let mut groups: Vec<(&str, Vec<&str>)> = Vec::new();
    for component in manifest.components() {
        let enabled = component.core || !disabled.contains(&component.id);
        if enabled != include_enabled {
            continue;
        }
        if let Some((_, labels)) = groups
            .iter_mut()
            .find(|(category, _)| *category == component.category)
        {
            labels.push(&component.label);
        } else {
            groups.push((&component.category, vec![&component.label]));
        }
    }
    groups
}

fn print_summary_groups(groups: &[(&str, Vec<&str>)]) {
    for (category, labels) in groups {
        ui::print_labeled(
            "    ",
            crate::manifest::category_label(category),
            &labels.join(", "),
            12,
        );
    }
}

pub(crate) fn enabled(manifest: &Manifest, disabled: &BTreeSet<String>, id: &str) -> bool {
    manifest.is_enabled(id, disabled).unwrap_or(false)
}

fn enabled_paths(manifest: &Manifest, disabled: &BTreeSet<String>) -> Vec<String> {
    manifest
        .components()
        .iter()
        .filter(|component| component.core || !disabled.contains(&component.id))
        .flat_map(|component| component.paths.iter().cloned())
        .collect()
}

fn destination_for(home: &Path, relative: &str) -> Option<PathBuf> {
    if let Some(rest) = relative.strip_prefix("config/") {
        Some(home.join(".config").join(rest))
    } else {
        relative.strip_prefix("home/").map(|rest| home.join(rest))
    }
}

fn backup_for(backup: &Path, relative: &str) -> Option<PathBuf> {
    if let Some(rest) = relative.strip_prefix("config/") {
        Some(backup.join("config").join(rest))
    } else {
        relative
            .strip_prefix("home/")
            .map(|rest| backup.join("home").join(rest))
    }
}

pub(crate) fn filtered_packages(path: &Path, disabled: &BTreeSet<String>) -> Vec<String> {
    let Ok(content) = fs::read_to_string(path) else {
        return Vec::new();
    };

    content
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty() && !line.starts_with('#'))
        .map(|line| line.split_whitespace().collect::<String>())
        .filter(|package| !package.is_empty() && !disabled.contains(package))
        .collect()
}

pub(crate) fn gtk_theme_valid(theme_dir: &Path) -> bool {
    gtk_css_valid(&theme_dir.join("gtk-3.0/gtk.css"))
        && gtk_css_valid(&theme_dir.join("gtk-4.0/gtk.css"))
        && gtk_css_valid(&theme_dir.join("gtk-4.0/gtk-dark.css"))
}

fn gtk_css_valid(path: &Path) -> bool {
    let Ok(metadata) = fs::metadata(path) else {
        return false;
    };
    if metadata.len() <= 1024 {
        return false;
    }
    fs::read_to_string(path)
        .map(|content| content.contains("colors.css"))
        .unwrap_or(false)
}

fn ini_value(content: &str, key: &str) -> Option<String> {
    content.lines().find_map(|line| {
        let (name, value) = line.split_once('=')?;
        (name.trim() == key).then(|| value.trim().to_string())
    })
}

fn service_enabled(service: &str) -> bool {
    Command::new("systemctl")
        .args(["is-enabled", "--quiet", service])
        .status()
        .map(|status| status.success())
        .unwrap_or(false)
}

fn service_active(service: &str) -> bool {
    Command::new("systemctl")
        .args(["is-active", "--quiet", service])
        .status()
        .map(|status| status.success())
        .unwrap_or(false)
}

pub(crate) fn current_user() -> String {
    env::var("USER")
        .or_else(|_| env::var("LOGNAME"))
        .unwrap_or_else(|_| {
            process::output("id", &["-un"])
                .map(|output| String::from_utf8_lossy(&output.stdout).trim().to_string())
                .unwrap_or_else(|| "user".to_string())
        })
}

fn user_in_group(group: &str) -> bool {
    process::output("id", &["-nG"])
        .map(|output| {
            String::from_utf8_lossy(&output.stdout)
                .split_whitespace()
                .any(|name| name == group)
        })
        .unwrap_or(false)
}

pub(crate) fn error_log_path(home: &Path, dry_run: bool) -> Option<PathBuf> {
    if dry_run {
        // A dry run must not change any files, even a log file.
        return None;
    }
    let path = home.join("install_errors.log");
    let _ = fs::write(&path, "");
    Some(path)
}

pub(crate) fn timestamp() -> String {
    let now = unsafe { libc::time(std::ptr::null_mut()) };
    let mut value: libc::tm = unsafe { std::mem::zeroed() };
    // SAFETY: `now` and `value` are valid pointers for the duration of the call.
    unsafe { libc::localtime_r(&now, &mut value) };
    format!(
        "{:04}{:02}{:02}_{:02}{:02}{:02}",
        value.tm_year + 1900,
        value.tm_mon + 1,
        value.tm_mday,
        value.tm_hour,
        value.tm_min,
        value.tm_sec
    )
}

pub(crate) fn unique_suffix() -> u128 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|duration| duration.as_nanos())
        .unwrap_or(0)
}

pub(crate) fn strs<const N: usize>(values: [&str; N]) -> Vec<String> {
    values.into_iter().map(str::to_string).collect()
}

pub(crate) struct TempFile(PathBuf);

impl Drop for TempFile {
    fn drop(&mut self) {
        let _ = fs::remove_file(&self.0);
    }
}

pub(crate) struct TempDir(PathBuf);

impl TempDir {
    pub(crate) fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for TempDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

pub(crate) fn temp_dir(prefix: &str) -> Result<TempDir> {
    temp_dir_in(&env::temp_dir(), prefix)
}

fn temp_dir_in(parent: &Path, prefix: &str) -> Result<TempDir> {
    let path = parent.join(format!(
        "{prefix}-{}-{}",
        std::process::id(),
        unique_suffix()
    ));
    fs::create_dir_all(&path).with_context(|| format!("could not create {}", path.display()))?;
    Ok(TempDir(path))
}

pub(crate) struct Ctx {
    pub(crate) root: PathBuf,
    pub(crate) home: PathBuf,
    pub(crate) user: String,
    pub(crate) backup_dir: PathBuf,
    pub(crate) dry_run: bool,
    /// Running inside a chroot (a new system installed from the live ISO).
    pub(crate) chroot: bool,
    pub(crate) error_log: Option<PathBuf>,
}

impl Ctx {
    pub(crate) fn new(root: &Path, home: &Path, dry_run: bool) -> Self {
        Self {
            root: root.to_path_buf(),
            home: home.to_path_buf(),
            user: current_user(),
            backup_dir: home.join(".mixtap3_backup").join(timestamp()),
            dry_run,
            chroot: in_chroot(),
            error_log: error_log_path(home, dry_run),
        }
    }

    /// Run gsettings, inside a private D-Bus session when there is none
    /// (from a TTY or a chroot), so the values still reach dconf.
    pub(crate) fn gsettings(&self, args: &[String]) -> bool {
        if env::var_os("DBUS_SESSION_BUS_ADDRESS").is_none()
            && process::which("dbus-run-session").is_some()
        {
            let mut command = strs(["--", "gsettings"]);
            command.extend(args.iter().cloned());
            return self.run_quiet("dbus-run-session", &command);
        }
        self.run_quiet("gsettings", args)
    }

    pub(crate) fn info(&self, message: &str) {
        ui::info(message);
    }

    pub(crate) fn ok(&self, message: &str) {
        ui::ok(message);
    }

    pub(crate) fn warn(&self, message: &str) {
        ui::warn(message);
        self.log(message);
    }

    pub(crate) fn section(&self, title: &str) {
        crate::cassette::step(title);
        ui::section(title);
    }

    fn log(&self, message: &str) {
        let Some(path) = &self.error_log else {
            return;
        };
        if let Ok(mut file) = fs::OpenOptions::new().append(true).create(true).open(path) {
            let _ = writeln!(file, "{message}");
        }
    }

    pub(crate) fn run(&self, program: &str, args: &[String]) -> bool {
        if self.dry_run {
            println!("[dry-run] {}", ui::command_line(program, args));
            return true;
        }
        self.execute(program, args, None)
    }

    pub(crate) fn run_in(&self, program: &str, args: &[String], cwd: &Path) -> bool {
        if self.dry_run {
            println!(
                "[dry-run] (cd {} && {})",
                cwd.display(),
                ui::command_line(program, args)
            );
            return true;
        }
        self.execute(program, args, Some(cwd))
    }

    pub(crate) fn run_quiet(&self, program: &str, args: &[String]) -> bool {
        if self.dry_run {
            println!("[dry-run] {}", ui::command_line(program, args));
            return true;
        }
        Command::new(program)
            .args(args)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|status| status.success())
            .unwrap_or(false)
    }

    pub(crate) fn run_checked(&self, program: &str, args: &[String]) -> Result<()> {
        if self.dry_run {
            println!("[dry-run] {}", ui::command_line(program, args));
            return Ok(());
        }
        let status = Command::new(program)
            .args(args)
            .status()
            .with_context(|| format!("could not run {program}"))?;
        if !status.success() {
            bail!("{program} failed with {status}");
        }
        Ok(())
    }

    pub(crate) fn execute(&self, program: &str, args: &[String], cwd: Option<&Path>) -> bool {
        let mut command = Command::new(program);
        command.args(args);
        if let Some(cwd) = cwd {
            command.current_dir(cwd);
        }
        match command.status() {
            Ok(status) => status.success(),
            Err(error) => {
                self.warn(&format!("could not run {program}: {error}"));
                false
            }
        }
    }

    /// Write a file that root owns, atomically.
    ///
    /// The contents go to a temporary file first and are only moved into
    /// place once they are complete. Writing straight to the destination
    /// truncates it before the data arrives, so a failure in the middle
    /// would leave a half written file behind. That matters for the files
    /// under /etc, where a broken sudoers rule locks every user out of
    /// sudo.
    ///
    /// A file under /etc/sudoers.d is also parsed with `visudo` before it
    /// replaces the installed one.
    pub(crate) fn write_root_file(&self, path: &str, contents: &str, mode: &str) -> bool {
        if self.dry_run {
            println!("[dry-run] would write {path}");
            return true;
        }

        let target = Path::new(path);
        let temporary = match target.file_name() {
            Some(name) => target.with_file_name(format!(".{}.mixtap3-new", name.to_string_lossy())),
            None => {
                self.warn(&format!("could not write {path}: invalid path"));
                return false;
            }
        };

        let mut child = match Command::new("sudo")
            .args(["tee", temporary.to_string_lossy().as_ref()])
            .stdin(Stdio::piped())
            .stdout(Stdio::null())
            .spawn()
        {
            Ok(child) => child,
            Err(error) => {
                self.warn(&format!("could not run sudo tee {path}: {error}"));
                return false;
            }
        };

        let written = match child.stdin.as_mut() {
            Some(stdin) => stdin.write_all(contents.as_bytes()).is_ok(),
            None => false,
        };
        // Dropping stdin closes the pipe so tee can finish and exit.
        drop(child.stdin.take());

        if !written {
            let _ = child.wait();
            let _ = Command::new("sudo")
                .args(["rm", "-f", temporary.to_string_lossy().as_ref()])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
            self.warn(&format!("could not write {path}: the write failed"));
            return false;
        }

        if !child.wait().map(|status| status.success()).unwrap_or(false) {
            let _ = Command::new("sudo")
                .args(["rm", "-f", temporary.to_string_lossy().as_ref()])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
            self.warn(&format!("could not write {path}"));
            return false;
        }

        // The mode is set on the temporary file, so the file is never
        // readable by other users even for an instant.
        if !Command::new("sudo")
            .args(["chmod", mode, temporary.to_string_lossy().as_ref()])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|status| status.success())
            .unwrap_or(false)
        {
            let _ = Command::new("sudo")
                .args(["rm", "-f", temporary.to_string_lossy().as_ref()])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
            self.warn(&format!("could not set the permissions of {path}"));
            return false;
        }

        // Parse the rule before it replaces the live one. A sudoers file
        // with a syntax error makes every sudo invocation fail, so an
        // invalid rule must never reach /etc/sudoers.d.
        if path.starts_with("/etc/sudoers.d/") {
            let validation = Command::new("sudo")
                .args(["visudo", "-c", "-f", temporary.to_string_lossy().as_ref()])
                .output();
            let valid = validation
                .as_ref()
                .map(|output| output.status.success())
                .unwrap_or(false);
            if !valid {
                let _ = Command::new("sudo")
                    .args(["rm", "-f", temporary.to_string_lossy().as_ref()])
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status();
                let reason = validation.ok().and_then(|output| {
                    let stderr = String::from_utf8_lossy(&output.stderr);
                    let stderr = stderr.trim();
                    (!stderr.is_empty()).then(|| stderr.to_string())
                });
                match reason {
                    Some(reason) => self.warn(&format!(
                        "could not validate {path}, the new rule was discarded: {reason}"
                    )),
                    None => self.warn(&format!(
                        "could not validate {path}, the new rule was discarded"
                    )),
                }
                return false;
            }
        }

        let moved = Command::new("sudo")
            .args(["mv", "-f", temporary.to_string_lossy().as_ref(), path])
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status()
            .map(|status| status.success())
            .unwrap_or(false);

        if !moved {
            let _ = Command::new("sudo")
                .args(["rm", "-f", temporary.to_string_lossy().as_ref()])
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .status();
            self.warn(&format!("could not move the new file into {path}"));
        }

        moved
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn wallpaper_release(good_checksum: bool) -> tempfile::TempDir {
        let release = tempfile::tempdir().expect("tempdir");
        let source = release.path().join("src");
        fs::create_dir_all(&source).expect("source");
        fs::write(source.join("a.jpg"), "a").expect("a");
        fs::write(source.join("b.PNG"), "b").expect("b");
        fs::write(source.join("notes.txt"), "not an image").expect("notes");
        let archive = release.path().join("wallpapers.tar.gz");
        let status = Command::new("tar")
            .arg("-czf")
            .arg(&archive)
            .arg("-C")
            .arg(&source)
            .arg(".")
            .status()
            .expect("tar");
        assert!(status.success());
        let sum = Command::new("sha256sum")
            .arg(&archive)
            .output()
            .expect("sha256sum");
        let line = String::from_utf8(sum.stdout).expect("utf8");
        let mut digest = line.split_whitespace().next().expect("digest").to_string();
        if !good_checksum {
            let first = if digest.starts_with('0') { "1" } else { "0" };
            digest.replace_range(0..1, first);
        }
        fs::write(
            release.path().join("SHA256SUMS"),
            format!("{digest}  wallpapers.tar.gz\n"),
        )
        .expect("sums");
        release
    }

    #[test]
    fn installs_wallpapers_without_overwriting_or_keeping_non_images() {
        let release = wallpaper_release(true);
        let home = tempfile::tempdir().expect("home");
        let ctx = Ctx::new(release.path(), home.path(), false);
        let dir = home.path().join("Pictures/Wallpapers");
        fs::create_dir_all(&dir).expect("dir");
        fs::write(dir.join("a.jpg"), "mine").expect("mine");
        let url = format!("file://{}", release.path().display());
        assert!(install_wallpapers_from(&ctx, &dir, &url));
        assert_eq!(fs::read_to_string(dir.join("a.jpg")).expect("a"), "mine");
        assert!(dir.join("b.PNG").exists());
        assert!(!dir.join("notes.txt").exists());
        let leftovers = fs::read_dir(home.path().join("Pictures"))
            .expect("pictures")
            .flatten()
            .filter(|entry| entry.file_name().to_string_lossy().starts_with('.'))
            .count();
        assert_eq!(leftovers, 0);
    }

    #[test]
    fn rejects_wallpapers_with_a_bad_checksum() {
        let release = wallpaper_release(false);
        let home = tempfile::tempdir().expect("home");
        let ctx = Ctx::new(release.path(), home.path(), false);
        let dir = home.path().join("Pictures/Wallpapers");
        let url = format!("file://{}", release.path().display());
        assert!(!install_wallpapers_from(&ctx, &dir, &url));
        assert!(!dir.join("b.PNG").exists());
    }

    #[test]
    fn filters_disabled_packages_and_comments() {
        let directory = tempfile::tempdir().expect("tempdir");
        let packages = directory.path().join("packages.txt");
        fs::write(&packages, "# comment\nkitty\nnvim\n\n  btop  \n").expect("write");

        let disabled: BTreeSet<String> = ["nvim".to_string()].into_iter().collect();
        let filtered = filtered_packages(&packages, &disabled);
        assert_eq!(filtered, vec!["kitty", "btop"]);
    }

    #[test]
    fn finds_the_sudoers_file_that_breaks_sudo() {
        let stderr =
            "/etc/sudoers.d/quickshell-battery:1:107: expected a fully-qualified path name\n";
        assert_eq!(
            sudoers_error_path(stderr).as_deref(),
            Some("/etc/sudoers.d/quickshell-battery")
        );
    }

    #[test]
    fn ignores_sudo_errors_that_are_not_a_broken_file() {
        assert_eq!(sudoers_error_path("sudo: a password is required\n"), None);
        assert_eq!(
            sudoers_error_path("sudo: 3 incorrect password attempts\n"),
            None
        );
        assert_eq!(sudoers_error_path(""), None);
    }

    #[test]
    fn the_sudoers_rule_allows_only_the_root_owned_helper() {
        let rule = battery_sudoers_rule("octo");
        assert_eq!(
            rule,
            "octo ALL=(ALL) NOPASSWD: /usr/local/bin/mixtap3-battery-limit\n"
        );
        assert!(
            !rule.contains('"'),
            "sudoers has no quoting, a quoted path breaks sudo: {rule:?}"
        );
        assert!(
            !rule.contains("/home/"),
            "the passwordless rule must not point into the home directory: {rule:?}"
        );
    }

    #[test]
    fn hwcontrol_unit_applies_saved_rgb_at_login() {
        let unit = hwcontrol_user_unit(Path::new(
            "/home/test/.config/quickshell/Scripts/system/hwcontrol.py",
        ));
        assert!(
            unit.contains(
                "ExecStart=/usr/bin/python3 /home/test/.config/quickshell/Scripts/system/hwcontrol.py apply\n"
            ),
            "unit must run the deployed helper: {unit:?}"
        );
        assert!(unit.contains("WantedBy=default.target"));
        assert!(unit.contains("Requires=mixtap3-openrgb-server.service"));
    }

    #[test]
    fn hwcontrol_server_unit_runs_the_openrgb_server() {
        let unit = hwcontrol_server_unit();
        assert!(unit.contains("ExecStart=/usr/bin/openrgb --server\n"));
        assert!(unit.contains("Restart=on-failure"));
    }

    #[test]
    fn tuya_shutdown_unit_runs_the_hook_as_the_user_before_the_network_stops() {
        let unit = tuya_shutdown_unit(
            "alice",
            Path::new("/home/alice/.config/quickshell/Scripts/tuya/mixtap3_tuya.py"),
        );
        assert!(unit.contains("User=alice\n"));
        assert!(unit.contains("RemainAfterExit=yes\n"));
        assert!(unit.contains(
            "ExecStop=/usr/bin/python3 \"/home/alice/.config/quickshell/Scripts/tuya/mixtap3_tuya.py\" shutdown-hook\n"
        ));
        assert!(unit.contains(
            "After=network-online.target NetworkManager.service dbus.service dbus.socket\n"
        ));
        assert!(unit.contains("WantedBy=multi-user.target"));
        assert!(
            !unit.contains("%h"),
            "%h is root's home in a system unit: {unit:?}"
        );
    }

    #[test]
    fn tuya_shutdown_unit_quotes_a_path_with_spaces() {
        let unit = tuya_shutdown_unit("bob", Path::new("/home/bob smith/x\"y%z/mixtap3_tuya.py"));
        assert!(
            unit.contains(
                "ExecStop=/usr/bin/python3 \"/home/bob smith/x\\\"y%%z/mixtap3_tuya.py\" shutdown-hook\n"
            ),
            "{unit:?}"
        );
    }

    #[test]
    fn tuya_venv_is_recreated_when_broken() {
        let venv = Path::new("/home/a/.local/share/mixtap3/tuya-sdk");
        let plain = tuya_venv_commands(venv, false);
        assert!(!plain[0].1.contains(&"--clear".to_string()));
        let cleared = tuya_venv_commands(venv, true);
        assert_eq!(
            cleared[0].1,
            strs([
                "-m",
                "venv",
                "--clear",
                "--system-site-packages",
                "/home/a/.local/share/mixtap3/tuya-sdk"
            ])
        );
        assert!(!tuya_venv_broken(Path::new("/nonexistent/tuya-sdk")));
        let dir = temp_dir("tuya-venv").expect("temp dir");
        assert!(
            tuya_venv_broken(dir.path()),
            "a dir without python is broken"
        );
    }

    #[test]
    fn tuya_venv_commands_are_argument_arrays() {
        let commands =
            tuya_venv_commands(Path::new("/home/a/.local/share/mixtap3/tuya-sdk"), false);
        assert_eq!(commands.len(), 2);
        assert_eq!(commands[0].0, "python3");
        assert_eq!(
            commands[0].1,
            strs([
                "-m",
                "venv",
                "--system-site-packages",
                "/home/a/.local/share/mixtap3/tuya-sdk"
            ])
        );
        assert_eq!(
            commands[1].0,
            "/home/a/.local/share/mixtap3/tuya-sdk/bin/pip"
        );
        assert!(commands[1]
            .1
            .contains(&"tuya-device-sharing-sdk".to_string()));
        assert!(commands[1].1.contains(&"qrcode".to_string()));
    }

    #[test]
    fn groups_the_summary_by_category() {
        let manifest = Manifest::parse(
            "id\tlabel\tcategory\tcore\tpaths\tpackages\ttheme\tfont\treload\tdescription\n\
             quickshell\tQuickshell shell\tcore\t1\tconfig/quickshell\tquickshell\t\t\t\tCore shell\n\
             kitty\tKitty terminal\tterminal\t0\tconfig/kitty\tkitty\tkitty\tkitty\t\tTerminal\n\
             nvim\tNeovim\tterminal\t0\tconfig/nvim\tnvim\tnvim\t\t\tEditor\n",
        )
        .expect("manifest");
        let disabled: BTreeSet<String> = ["nvim".to_string()].into_iter().collect();

        assert_eq!(
            summary_groups(&manifest, &disabled, true),
            vec![
                ("core", vec!["Quickshell shell"]),
                ("terminal", vec!["Kitty terminal"]),
            ]
        );
        assert_eq!(
            summary_groups(&manifest, &disabled, false),
            vec![("terminal", vec!["Neovim"])]
        );
    }

    #[test]
    fn maps_component_paths_to_home_and_backup() {
        let home = Path::new("/home/user");
        let backup = Path::new("/home/user/.mixtap3_backup/20260101_000000");

        assert_eq!(
            destination_for(home, "config/kitty"),
            Some(PathBuf::from("/home/user/.config/kitty"))
        );
        assert_eq!(
            destination_for(home, "home/.zshrc"),
            Some(PathBuf::from("/home/user/.zshrc"))
        );
        assert_eq!(
            backup_for(backup, "config/kitty"),
            Some(PathBuf::from(
                "/home/user/.mixtap3_backup/20260101_000000/config/kitty"
            ))
        );
        assert_eq!(destination_for(home, "etc/sddm.conf"), None);
    }

    #[test]
    fn reads_ini_values() {
        let content =
            "[Settings]\ngtk-theme-name=Material-Gnome\ngtk-application-prefer-dark-theme=1\n";
        assert_eq!(
            ini_value(content, "gtk-theme-name"),
            Some("Material-Gnome".to_string())
        );
        assert_eq!(
            ini_value(content, "gtk-application-prefer-dark-theme"),
            Some("1".to_string())
        );
        assert_eq!(ini_value(content, "missing"), None);
    }

    #[test]
    fn rejects_short_gtk_css_files() {
        let directory = tempfile::tempdir().expect("tempdir");
        let css = directory.path().join("gtk.css");
        fs::write(&css, "/* colors.css */\n").expect("write");
        assert!(!gtk_css_valid(&css));

        let mut content = "/* colors.css */\n".to_string();
        content.push_str(&"a".repeat(2048));
        fs::write(&css, content).expect("write");
        assert!(gtk_css_valid(&css));
    }
}
