//! AI agents: Engram memory and the Mixtap3 agent kit.
//!
//! When Claude Code, Claude Desktop or OpenCode is selected, this step:
//!
//! - installs Engram (`engram-bin` from the AUR, or the latest GitHub release),
//! - connects Engram's MCP server to every selected agent, so the memory is
//!   available the first time the agent is opened,
//! - deploys the agents (orchestrator on Opus, coder on Sonnet, quick tasks on
//!   Haiku), the skills and the shared instructions from the repository's
//!   `.claude/` and `ai/` folders.
//!
//! Every step only warns on failure: the agents still work without the kit.
//! Files that already exist are merged, never replaced: JSON settings keep
//! their other keys, and the instructions live between markers in
//! CLAUDE.md / AGENTS.md so the user's own text is preserved.

use anyhow::{Context, Result};
use serde_json::{json, Map, Value};
use std::collections::BTreeSet;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::{Duration, Instant};

use crate::install::{enabled, strs, temp_dir, Ctx};
use crate::manifest::Manifest;
use crate::process;

/// Components that are AI agents.
pub(crate) const AGENTS: [&str; 3] = ["claude-code", "claude-desktop", "opencode"];

const ENGRAM_PACKAGE: &str = "engram-bin";
const ENGRAM_RELEASES: &str =
    "https://api.github.com/repos/Gentleman-Programming/engram/releases/latest";
/// Arguments that start Engram's MCP server with the agent tool set.
const ENGRAM_MCP_ARGS: [&str; 2] = ["mcp", "--tools=agent"];

/// Agents and skills shipped by Mixtap3 carry this prefix, so updates replace
/// them without touching the user's own.
const KIT_PREFIX: &str = "mixtap3-";
const ORCHESTRATOR: &str = "mixtap3-orchestrator";

const BLOCK_BEGIN: &str =
    "<!-- mixtap3:begin (managed by the Mixtap3 installer; edits inside are replaced) -->";
const BLOCK_END: &str = "<!-- mixtap3:end -->";

/// Model ids OpenCode uses for the Claude aliases in the agent files.
///
/// OpenCode gets the free OpenCode models, tiered by task quality:
/// the strongest free model plans and does deep analysis (opus), a
/// fast-but-capable one writes and reviews code (sonnet), and the
/// lightest one only explores and runs commands (haiku). No paid
/// Anthropic models are required to use the kit with OpenCode.
fn opencode_model(alias: &str) -> Option<&'static str> {
    match alias {
        "opus" => Some("opencode/muse-ember-1.1-free"),
        "sonnet" => Some("opencode/deepseek-v4.1-flash-free"),
        "haiku" => Some("opencode/nemotron-3.5-lightning-free"),
        _ => None,
    }
}

/// Display names of the free models above, used to rewrite the tier
/// names (Opus/Sonnet/Haiku) in agent descriptions for OpenCode.
fn opencode_tier_names(text: &str) -> String {
    text.replace("Opus", "Muse Ember 1.1 Free")
        .replace("Sonnet", "DeepSeek V4.1 Flash Free")
        .replace("Haiku", "Nemotron 3.5 Lightning Free")
}

pub(crate) fn selected(manifest: &Manifest, disabled: &BTreeSet<String>) -> Vec<&'static str> {
    AGENTS
        .into_iter()
        .filter(|id| enabled(manifest, disabled, id))
        .collect()
}

pub(crate) fn configure(
    ctx: &Ctx,
    manifest: &Manifest,
    disabled: &BTreeSet<String>,
    helper: &str,
    no_packages: bool,
) {
    let agents = selected(manifest, disabled);
    if agents.is_empty() {
        ctx.info("No AI agent selected, skipping Engram and the agent kit.");
        return;
    }
    let claude = agents.contains(&"claude-code") || agents.contains(&"claude-desktop");
    let opencode = agents.contains(&"opencode");

    ctx.info("Installing Engram (persistent memory for AI agents)...");
    let engram = ensure_engram(ctx, helper, no_packages);
    match &engram {
        Some(path) => ctx.ok(&format!("Engram is ready: {}", path.display())),
        None if ctx.dry_run => {}
        None => ctx.warn("Could not install Engram; the agents will work without memory."),
    }

    ctx.info("Deploying the Mixtap3 agents, skills and instructions...");
    if claude {
        deploy_claude_kit(ctx);
    }
    if opencode {
        deploy_opencode_kit(ctx, !claude);
    }

    // A dry run shows the connections with the command name.
    let Some(engram) = engram.or_else(|| ctx.dry_run.then(|| PathBuf::from("engram"))) else {
        return;
    };
    let command = engram.to_string_lossy().to_string();
    if agents.contains(&"claude-code") {
        connect_claude_code(ctx, &command);
    }
    if agents.contains(&"claude-desktop") {
        connect_claude_desktop(ctx, &command);
    }
    if opencode {
        connect_opencode(ctx, &command);
    }
}

// ── Engram ──────────────────────────────────────────────────────────────────

fn ensure_engram(ctx: &Ctx, helper: &str, no_packages: bool) -> Option<PathBuf> {
    if let Some(path) = find_engram(ctx) {
        return Some(path);
    }
    if ctx.dry_run {
        println!("[dry-run] would install {ENGRAM_PACKAGE} with {helper}, or the latest Engram release into ~/.local/bin");
        return None;
    }
    if no_packages {
        ctx.warn("Engram is not installed and --no-packages was given.");
        return None;
    }

    if crate::aur::installed(helper)
        && ctx.run(
            helper,
            &strs(["-S", "--needed", "--noconfirm", ENGRAM_PACKAGE]),
        )
    {
        if let Some(path) = find_engram(ctx) {
            return Some(path);
        }
    }

    ctx.info("Installing Engram from its latest GitHub release...");
    install_engram_release(ctx)
}

fn find_engram(ctx: &Ctx) -> Option<PathBuf> {
    process::which("engram").or_else(|| {
        let local = ctx.home.join(".local/bin/engram");
        local.is_file().then_some(local)
    })
}

fn release_arch() -> Option<&'static str> {
    match std::env::consts::ARCH {
        "x86_64" => Some("amd64"),
        "aarch64" => Some("arm64"),
        _ => None,
    }
}

fn install_engram_release(ctx: &Ctx) -> Option<PathBuf> {
    let arch = release_arch()?;
    let release = Command::new("curl")
        .args([
            "-fsSL",
            "--retry",
            "3",
            "--connect-timeout",
            "15",
            ENGRAM_RELEASES,
        ])
        .stdin(Stdio::null())
        .output()
        .ok()
        .filter(|output| output.status.success())?;
    let release: Value = serde_json::from_slice(&release.stdout).ok()?;
    let assets = release.get("assets")?.as_array()?;
    let url_of = |predicate: &dyn Fn(&str) -> bool| {
        assets.iter().find_map(|asset| {
            let name = asset.get("name")?.as_str()?;
            predicate(name)
                .then(|| {
                    asset
                        .get("browser_download_url")?
                        .as_str()
                        .map(str::to_string)
                })
                .flatten()
                .map(|url| (name.to_string(), url))
        })
    };
    let suffix = format!("_linux_{arch}.tar.gz");
    let (archive_name, archive_url) = url_of(&|name: &str| name.ends_with(&suffix))?;
    let checksums = url_of(&|name: &str| name.ends_with("checksums.txt"));

    let temp = temp_dir("mixtap3-engram").ok()?;
    let work = temp.path();
    let download = |url: &str, name: &str| {
        let target = work.join(name).to_string_lossy().to_string();
        ctx.run(
            "curl",
            &strs([
                "-fsSL",
                "--retry",
                "3",
                "--connect-timeout",
                "15",
                "-o",
                target.as_str(),
                url,
            ]),
        )
    };
    if !download(&archive_url, &archive_name) {
        return None;
    }
    if let Some((name, url)) = checksums {
        if download(&url, &name)
            && !ctx.run_in(
                "sha256sum",
                &strs(["--check", "--ignore-missing", "--status", name.as_str()]),
                work,
            )
        {
            ctx.warn("Engram checksum mismatch; discarding the download.");
            return None;
        }
    }
    let archive = work.join(&archive_name).to_string_lossy().to_string();
    let extract = work.join("extract");
    fs::create_dir_all(&extract).ok()?;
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
        return None;
    }
    let binary = find_file(&extract, "engram")?;
    let destination = ctx.home.join(".local/bin/engram");
    fs::create_dir_all(destination.parent()?).ok()?;
    let binary_string = binary.to_string_lossy().to_string();
    let destination_string = destination.to_string_lossy().to_string();
    ctx.run(
        "install",
        &strs(["-m755", binary_string.as_str(), destination_string.as_str()]),
    )
    .then_some(destination)
}

fn find_file(dir: &Path, name: &str) -> Option<PathBuf> {
    for entry in fs::read_dir(dir).ok()?.flatten() {
        let path = entry.path();
        if path.is_dir() {
            if let Some(found) = find_file(&path, name) {
                return Some(found);
            }
        } else if path.file_name().is_some_and(|file| file == name) {
            return Some(path);
        }
    }
    None
}

/// Run `engram setup <agent>`, Engram's own integration (MCP entry, plugin and
/// hooks). It runs without a terminal and is stopped after two minutes so an
/// unexpected prompt can never hang the installer.
fn engram_setup(ctx: &Ctx, engram: &str, agent: &str) -> bool {
    if ctx.dry_run {
        println!("[dry-run] {engram} setup {agent}");
        return true;
    }
    let child = Command::new(engram)
        .args(["setup", agent])
        .stdin(Stdio::null())
        .spawn();
    let Ok(mut child) = child else {
        return false;
    };
    let started = Instant::now();
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return status.success(),
            Ok(None) if started.elapsed() > Duration::from_secs(120) => {
                let _ = child.kill();
                let _ = child.wait();
                ctx.warn(&format!(
                    "engram setup {agent} took too long and was stopped."
                ));
                return false;
            }
            Ok(None) => thread::sleep(Duration::from_millis(200)),
            Err(_) => return false,
        }
    }
}

fn file_mentions(path: &Path, needle: &str) -> bool {
    fs::read_to_string(path).is_ok_and(|content| content.contains(needle))
}

fn connect_claude_code(ctx: &Ctx, engram: &str) {
    ctx.info("Connecting Engram to Claude Code...");
    let claude_json = ctx.home.join(".claude.json");
    let connected = || {
        file_mentions(&claude_json, "engram")
            || file_mentions(&ctx.home.join(".claude/settings.json"), "engram")
    };
    if !ctx.dry_run && connected() {
        ctx.ok("Engram is already connected to Claude Code.");
        return;
    }

    engram_setup(ctx, engram, "claude-code");
    if ctx.dry_run || connected() {
        ctx.ok("Engram connected to Claude Code.");
        return;
    }

    if process::which("claude").is_some() {
        let mut command = strs([
            "mcp",
            "add",
            "--transport",
            "stdio",
            "--scope",
            "user",
            "engram",
            "--",
            engram,
        ]);
        command.extend(ENGRAM_MCP_ARGS.iter().map(|arg| arg.to_string()));
        if ctx.run_quiet("claude", &command) && connected() {
            ctx.ok("Engram connected to Claude Code.");
            return;
        }
    }

    // Last resort: the user-scope MCP servers live in ~/.claude.json.
    let entry = json!({
        "type": "stdio",
        "command": engram,
        "args": ENGRAM_MCP_ARGS,
        "env": {},
    });
    match merge_json(ctx, &claude_json, &["mcpServers", "engram"], entry, false) {
        Ok(_) => ctx.ok("Engram connected to Claude Code."),
        Err(error) => ctx.warn(&format!(
            "Could not connect Engram to Claude Code: {error:#}"
        )),
    }
}

fn connect_claude_desktop(ctx: &Ctx, engram: &str) {
    ctx.info("Connecting Engram to Claude Desktop...");
    let config = ctx.home.join(".config/Claude/claude_desktop_config.json");
    let entry = json!({ "command": engram, "args": ENGRAM_MCP_ARGS });
    match merge_json(ctx, &config, &["mcpServers", "engram"], entry, false) {
        Ok(true) => ctx.ok("Engram connected to Claude Desktop."),
        Ok(false) => ctx.ok("Engram is already connected to Claude Desktop."),
        Err(error) => ctx.warn(&format!(
            "Could not connect Engram to Claude Desktop: {error:#}"
        )),
    }
}

fn opencode_config(ctx: &Ctx) -> PathBuf {
    let dir = ctx.home.join(".config/opencode");
    let jsonc = dir.join("opencode.jsonc");
    if jsonc.is_file() {
        jsonc
    } else {
        dir.join("opencode.json")
    }
}

fn connect_opencode(ctx: &Ctx, engram: &str) {
    ctx.info("Connecting Engram to OpenCode...");
    if !ctx.dry_run && file_mentions(&opencode_config(ctx), "engram") {
        ctx.ok("Engram is already connected to OpenCode.");
        return;
    }
    engram_setup(ctx, engram, "opencode");
    let config = opencode_config(ctx);
    if ctx.dry_run || file_mentions(&config, "engram") {
        ctx.ok("Engram connected to OpenCode.");
        return;
    }
    if config
        .extension()
        .is_some_and(|extension| extension == "jsonc")
    {
        ctx.warn("Could not connect Engram to OpenCode: add it to opencode.jsonc with `opencode mcp add engram -- engram mcp`.");
        return;
    }

    let mut command = vec![Value::from(engram)];
    command.extend(ENGRAM_MCP_ARGS.iter().map(|arg| Value::from(*arg)));
    let entry = json!({ "type": "local", "command": command });
    // OpenCode 2 nests the servers under "mcp.servers"; keep the older flat
    // layout when the file already uses it.
    let existing = read_json(&config).ok().flatten();
    let flat = existing
        .as_ref()
        .and_then(|value| value.get("mcp"))
        .and_then(Value::as_object)
        .is_some_and(|mcp| !mcp.is_empty() && !mcp.contains_key("servers"));
    let result = if flat {
        let mut entry = entry;
        entry["enabled"] = Value::Bool(true);
        merge_json(ctx, &config, &["mcp", "engram"], entry, false)
    } else {
        merge_json(ctx, &config, &["mcp", "servers", "engram"], entry, false)
    };
    if existing.is_none() && !ctx.dry_run {
        let _ = merge_json(
            ctx,
            &config,
            &["$schema"],
            Value::from("https://opencode.ai/config.json"),
            false,
        );
    }
    match result {
        Ok(_) => ctx.ok("Engram connected to OpenCode."),
        Err(error) => ctx.warn(&format!("Could not connect Engram to OpenCode: {error:#}")),
    }
}

// ── agent kit ───────────────────────────────────────────────────────────────

fn kit_agents(ctx: &Ctx) -> Vec<PathBuf> {
    let mut agents: Vec<PathBuf> = fs::read_dir(ctx.root.join(".claude/agents"))
        .map(|entries| {
            entries
                .flatten()
                .map(|entry| entry.path())
                .filter(|path| {
                    path.extension().is_some_and(|extension| extension == "md")
                        && path
                            .file_name()
                            .is_some_and(|name| name.to_string_lossy().starts_with(KIT_PREFIX))
                })
                .collect()
        })
        .unwrap_or_default();
    agents.sort();
    agents
}

fn kit_skills(ctx: &Ctx) -> Vec<PathBuf> {
    let mut skills: Vec<PathBuf> = fs::read_dir(ctx.root.join(".claude/skills"))
        .map(|entries| {
            entries
                .flatten()
                .map(|entry| entry.path())
                .filter(|path| {
                    path.join("SKILL.md").is_file()
                        && path
                            .file_name()
                            .is_some_and(|name| name.to_string_lossy().starts_with(KIT_PREFIX))
                })
                .collect()
        })
        .unwrap_or_default();
    skills.sort();
    skills
}

fn instructions(ctx: &Ctx) -> Option<String> {
    fs::read_to_string(ctx.root.join("ai/instructions.md")).ok()
}

fn deploy_claude_kit(ctx: &Ctx) {
    let claude_dir = ctx.home.join(".claude");
    let agents = kit_agents(ctx);
    let skills = kit_skills(ctx);
    copy_agents(ctx, &agents, &claude_dir.join("agents"));
    copy_skills(ctx, &skills, &claude_dir.join("skills"));

    if let Some(text) = instructions(ctx) {
        match write_block(ctx, &claude_dir.join("CLAUDE.md"), &text) {
            Ok(()) => ctx.ok("Instructions added to ~/.claude/CLAUDE.md."),
            Err(error) => ctx.warn(&format!("Could not update ~/.claude/CLAUDE.md: {error:#}")),
        }
    }

    // Opus orchestrates by default; the user's own choices are kept.
    let settings = claude_dir.join("settings.json");
    let agent = merge_json(ctx, &settings, &["agent"], Value::from(ORCHESTRATOR), true);
    let model = merge_json(ctx, &settings, &["model"], Value::from("opus"), true);
    match (agent, model) {
        (Ok(_), Ok(_)) => ctx.ok(&format!(
            "Claude Code starts as {ORCHESTRATOR} (Opus plans, Sonnet codes, Haiku runs the simple tasks)."
        )),
        (Err(error), _) | (_, Err(error)) => {
            ctx.warn(&format!("Could not update ~/.claude/settings.json: {error:#}"))
        }
    }
    ctx.ok(&format!(
        "{} agents and {} skills installed in ~/.claude.",
        agents.len(),
        skills.len()
    ));
}

fn deploy_opencode_kit(ctx: &Ctx, copy_skills_too: bool) {
    let dir = ctx.home.join(".config/opencode");
    let agents = kit_agents(ctx);
    let mut written = 0;
    for agent in &agents {
        let Ok(content) = fs::read_to_string(agent) else {
            continue;
        };
        let Some(converted) = to_opencode_agent(&content) else {
            ctx.warn(&format!(
                "Could not convert {} for OpenCode.",
                agent.display()
            ));
            continue;
        };
        let Some(name) = agent.file_name() else {
            continue;
        };
        if write_file(ctx, &dir.join("agents").join(name), &converted).is_ok() {
            written += 1;
        }
    }

    // OpenCode also reads ~/.claude/skills; copy them only when the Claude kit
    // is not installed, so each skill is listed once.
    let skills = kit_skills(ctx);
    if copy_skills_too {
        copy_skills(ctx, &skills, &dir.join("skills"));
    }

    if let Some(text) = instructions(ctx) {
        match write_block(ctx, &dir.join("AGENTS.md"), &text) {
            Ok(()) => ctx.ok("Instructions added to ~/.config/opencode/AGENTS.md."),
            Err(error) => ctx.warn(&format!(
                "Could not update ~/.config/opencode/AGENTS.md: {error:#}"
            )),
        }
    }
    ctx.ok(&format!(
        "{written} agents installed in ~/.config/opencode ({} skills available).",
        skills.len()
    ));
}

fn copy_agents(ctx: &Ctx, agents: &[PathBuf], destination: &Path) {
    for agent in agents {
        let Some(name) = agent.file_name() else {
            continue;
        };
        if let Ok(content) = fs::read_to_string(agent) {
            let _ = write_file(ctx, &destination.join(name), &content);
        }
    }
}

fn copy_skills(ctx: &Ctx, skills: &[PathBuf], destination: &Path) {
    for skill in skills {
        let Some(name) = skill.file_name() else {
            continue;
        };
        let target = destination.join(name);
        if ctx.dry_run {
            println!("[dry-run] would install skill {}", target.display());
            continue;
        }
        // Skills shipped by Mixtap3 are replaced as a whole on every run.
        let _ = fs::remove_dir_all(&target);
        if fs::create_dir_all(destination).is_err() {
            continue;
        }
        let source = skill.to_string_lossy().to_string();
        let target_string = target.to_string_lossy().to_string();
        if !ctx.run_quiet("cp", &strs(["-a", source.as_str(), target_string.as_str()])) {
            ctx.warn(&format!(
                "Could not install the {} skill.",
                name.to_string_lossy()
            ));
        }
    }
}

/// Split a Markdown file into its YAML front matter and body.
fn front_matter(content: &str) -> Option<(Vec<(String, String)>, &str)> {
    let rest = content.strip_prefix("---\n")?;
    let end = rest.find("\n---\n")?;
    let fields = rest[..end]
        .lines()
        .filter_map(|line| {
            let (key, value) = line.split_once(':')?;
            if key.starts_with(' ') {
                return None;
            }
            let value = value.trim().trim_matches('"').to_string();
            Some((key.trim().to_string(), value))
        })
        .collect();
    Some((fields, &rest[end + 5..]))
}

/// Turn a Claude Code agent into an OpenCode agent: the orchestrator becomes a
/// primary agent and the rest subagents, with the same model tier.
pub(crate) fn to_opencode_agent(content: &str) -> Option<String> {
    let (fields, body) = front_matter(content)?;
    let get = |key: &str| {
        fields
            .iter()
            .find(|(name, _)| name == key)
            .map(|(_, value)| value.as_str())
    };
    let name = get("name")?;
    let description = get("description")?;
    let mode = if name == ORCHESTRATOR {
        "primary"
    } else {
        "subagent"
    };
    let mut out = String::from("---\n");
    out.push_str(&format!(
        "description: \"{}\"\n",
        opencode_tier_names(description)
            .replace('\\', "\\\\")
            .replace('"', "\\\"")
    ));
    out.push_str(&format!("mode: {mode}\n"));
    if let Some(model) = get("model").and_then(opencode_model) {
        out.push_str(&format!("model: {model}\n"));
    }
    out.push_str("---\n");
    out.push_str(&opencode_tier_names(body));
    Some(out)
}

/// Insert or replace the managed block in a Markdown file.
pub(crate) fn with_block(existing: &str, text: &str) -> String {
    let block = format!("{BLOCK_BEGIN}\n{}\n{BLOCK_END}\n", text.trim_end());
    if let (Some(start), Some(end)) = (existing.find(BLOCK_BEGIN), existing.find(BLOCK_END)) {
        if start < end {
            let after = &existing[end + BLOCK_END.len()..];
            let after = after.strip_prefix('\n').unwrap_or(after);
            return format!("{}{block}{after}", &existing[..start]);
        }
    }
    if existing.trim().is_empty() {
        return block;
    }
    format!("{}\n\n{block}", existing.trim_end())
}

fn write_block(ctx: &Ctx, path: &Path, text: &str) -> Result<()> {
    let existing = fs::read_to_string(path).unwrap_or_default();
    write_file(ctx, path, &with_block(&existing, text))
}

fn write_file(ctx: &Ctx, path: &Path, content: &str) -> Result<()> {
    if ctx.dry_run {
        println!("[dry-run] would write {}", path.display());
        return Ok(());
    }
    if fs::read_to_string(path).is_ok_and(|current| current == content) {
        return Ok(());
    }
    backup(ctx, path);
    let parent = path.parent().context("invalid path")?;
    fs::create_dir_all(parent).with_context(|| format!("could not create {}", parent.display()))?;
    let temporary = path.with_extension("mixtap3-new");
    fs::write(&temporary, content)
        .with_context(|| format!("could not write {}", temporary.display()))?;
    fs::rename(&temporary, path).with_context(|| format!("could not replace {}", path.display()))
}

/// Keep a copy of a file the installer is about to change.
fn backup(ctx: &Ctx, path: &Path) {
    if !path.is_file() {
        return;
    }
    let relative = path.strip_prefix(&ctx.home).unwrap_or(path);
    let target = ctx.backup_dir.join("ai").join(relative);
    if target.exists() {
        return;
    }
    if let Some(parent) = target.parent() {
        let _ = fs::create_dir_all(parent);
    }
    let _ = fs::copy(path, target);
}

fn read_json(path: &Path) -> Result<Option<Value>> {
    if !path.is_file() {
        return Ok(None);
    }
    let content =
        fs::read_to_string(path).with_context(|| format!("could not read {}", path.display()))?;
    if content.trim().is_empty() {
        return Ok(None);
    }
    serde_json::from_str(&content)
        .map(Some)
        .with_context(|| format!("{} is not valid JSON; leaving it untouched", path.display()))
}

/// Set `keys` to `value` in a JSON file, keeping every other key. With
/// `keep_existing`, a value the user already set wins. Returns whether the
/// file changed. A file that is not valid JSON is never overwritten.
pub(crate) fn merge_json(
    ctx: &Ctx,
    path: &Path,
    keys: &[&str],
    value: Value,
    keep_existing: bool,
) -> Result<bool> {
    if ctx.dry_run {
        println!(
            "[dry-run] would set {} in {}",
            keys.join("."),
            path.display()
        );
        return Ok(true);
    }
    let mut root = read_json(path)?.unwrap_or_else(|| Value::Object(Map::new()));
    if !set_path(&mut root, keys, value, keep_existing)? {
        return Ok(false);
    }
    let mut text = serde_json::to_string_pretty(&root)?;
    text.push('\n');
    write_file(ctx, path, &text)?;
    Ok(true)
}

pub(crate) fn set_path(
    root: &mut Value,
    keys: &[&str],
    value: Value,
    keep_existing: bool,
) -> Result<bool> {
    let Some((last, parents)) = keys.split_last() else {
        return Ok(false);
    };
    let mut node = root;
    for key in parents {
        let object = node
            .as_object_mut()
            .with_context(|| format!("expected an object around {key:?}"))?;
        node = object
            .entry(key.to_string())
            .or_insert_with(|| Value::Object(Map::new()));
    }
    let object = node
        .as_object_mut()
        .with_context(|| format!("expected an object around {last:?}"))?;
    match object.get(*last) {
        Some(current) if keep_existing || *current == value => Ok(false),
        _ => {
            object.insert(last.to_string(), value);
            Ok(true)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn repo_root() -> PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR"))
            .parent()
            .expect("repo root")
            .to_path_buf()
    }

    #[test]
    fn deploys_the_kit_into_a_home() {
        let home = tempfile::tempdir().expect("tempdir");
        let ctx = Ctx::new(&repo_root(), home.path(), false);
        let claude = home.path().join(".claude");
        fs::create_dir_all(&claude).expect("claude dir");
        fs::write(claude.join("CLAUDE.md"), "# My notes\n").expect("notes");
        fs::write(claude.join("settings.json"), "{\"model\": \"sonnet\"}").expect("settings");

        deploy_claude_kit(&ctx);
        deploy_opencode_kit(&ctx, false);
        deploy_claude_kit(&ctx); // a second run changes nothing

        assert!(claude.join("agents/mixtap3-orchestrator.md").is_file());
        assert!(claude.join("agents/mixtap3-coder.md").is_file());
        assert!(claude.join("skills/mixtap3-installer/SKILL.md").is_file());
        let notes = fs::read_to_string(claude.join("CLAUDE.md")).expect("notes");
        assert!(notes.starts_with("# My notes\n"));
        assert_eq!(notes.matches(BLOCK_BEGIN).count(), 1);
        assert!(notes.contains("Engram"));

        let settings: Value =
            serde_json::from_str(&fs::read_to_string(claude.join("settings.json")).expect("read"))
                .expect("json");
        assert_eq!(settings["model"], "sonnet", "the user's model is kept");
        assert_eq!(settings["agent"], ORCHESTRATOR);

        let opencode = home.path().join(".config/opencode");
        let orchestrator =
            fs::read_to_string(opencode.join("agents/mixtap3-orchestrator.md")).expect("agent");
        assert!(orchestrator.contains("mode: primary"));
        assert!(orchestrator.contains("model: opencode/muse-ember-1.1-free"));
        let runner = fs::read_to_string(opencode.join("agents/mixtap3-runner.md")).expect("agent");
        assert!(runner.contains("mode: subagent"));
        assert!(runner.contains("model: opencode/nemotron-3.5-lightning-free"));
        assert!(
            !runner.contains("Haiku"),
            "tier names are rewritten: {runner:?}"
        );
        assert!(opencode.join("AGENTS.md").is_file());
        // The Claude kit already provides the skills, which OpenCode reads.
        assert!(!opencode.join("skills").exists());
    }

    #[test]
    fn connects_engram_to_claude_desktop_and_opencode() {
        let home = tempfile::tempdir().expect("tempdir");
        let ctx = Ctx::new(&repo_root(), home.path(), false);
        let desktop = home
            .path()
            .join(".config/Claude/claude_desktop_config.json");
        fs::create_dir_all(desktop.parent().expect("parent")).expect("dir");
        fs::write(
            &desktop,
            "{\"mcpServers\": {\"other\": {\"command\": \"x\"}}}",
        )
        .expect("write");

        connect_claude_desktop(&ctx, "/usr/bin/engram");
        let config: Value =
            serde_json::from_str(&fs::read_to_string(&desktop).expect("read")).expect("json");
        assert_eq!(config["mcpServers"]["other"]["command"], "x");
        assert_eq!(config["mcpServers"]["engram"]["command"], "/usr/bin/engram");
        assert_eq!(config["mcpServers"]["engram"]["args"][0], "mcp");

        // engram itself is missing here, so the JSON fallback writes the entry.
        connect_opencode(&ctx, "/nonexistent/engram");
        let opencode: Value = serde_json::from_str(
            &fs::read_to_string(home.path().join(".config/opencode/opencode.json")).expect("read"),
        )
        .expect("json");
        assert_eq!(
            opencode["mcp"]["servers"]["engram"]["command"][0],
            "/nonexistent/engram"
        );
        assert_eq!(opencode["$schema"], "https://opencode.ai/config.json");
    }

    #[test]
    fn converts_agents_for_opencode() {
        let agent = "---\nname: mixtap3-coder\ndescription: Writes code: features, fixes\nmodel: sonnet\ntools: Read, Edit\ncolor: blue\n---\nYou write code.\n";
        let converted = to_opencode_agent(agent).expect("converted");
        assert!(converted.starts_with("---\ndescription: \"Writes code: features, fixes\"\nmode: subagent\nmodel: opencode/deepseek-v4.1-flash-free\n---\n"));
        assert!(converted.ends_with("You write code.\n"));

        let primary = agent
            .replace("mixtap3-coder", ORCHESTRATOR)
            .replace("sonnet", "opus");
        let converted = to_opencode_agent(&primary).expect("converted");
        assert!(converted.contains("mode: primary\nmodel: opencode/muse-ember-1.1-free\n"));
        assert!(to_opencode_agent("no front matter").is_none());

        // Tier names in descriptions/bodies become the free model names.
        let scout = "---\nname: mixtap3-scout\ndescription: Fast exploration on Haiku\nmodel: haiku\n---\nYou are the scout on Haiku.\n";
        let converted = to_opencode_agent(scout).expect("converted");
        assert!(converted.contains("Fast exploration on Nemotron 3.5 Lightning Free"));
        assert!(converted.contains("model: opencode/nemotron-3.5-lightning-free\n"));
        assert!(!converted.contains("Haiku"));
    }

    #[test]
    fn managed_block_is_appended_then_replaced() {
        let first = with_block("# Mine\n\nKeep me.\n", "v1");
        assert!(first.starts_with("# Mine\n\nKeep me.\n\n"));
        assert!(first.contains("\nv1\n"));
        let second = with_block(&first, "v2");
        assert!(second.contains("Keep me."));
        assert!(second.contains("\nv2\n"));
        assert!(!second.contains("v1"));
        assert_eq!(second.matches(BLOCK_BEGIN).count(), 1);
        assert_eq!(
            with_block("", "only"),
            format!("{BLOCK_BEGIN}\nonly\n{BLOCK_END}\n")
        );
    }

    #[test]
    fn json_paths_are_merged_without_losing_keys() {
        let mut root = json!({ "theme": "dark", "mcpServers": { "other": {} } });
        let changed = set_path(
            &mut root,
            &["mcpServers", "engram"],
            json!({"command": "engram"}),
            false,
        )
        .expect("set");
        assert!(changed);
        assert_eq!(root["theme"], "dark");
        assert!(root["mcpServers"]["other"].is_object());
        assert_eq!(root["mcpServers"]["engram"]["command"], "engram");

        // The user's own choice wins when keep_existing is set.
        let mut settings = json!({ "model": "sonnet" });
        assert!(!set_path(&mut settings, &["model"], json!("opus"), true).expect("set"));
        assert_eq!(settings["model"], "sonnet");
        assert!(set_path(&mut settings, &["agent"], json!(ORCHESTRATOR), true).expect("set"));
    }
}
