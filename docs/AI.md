# AI agents, Engram memory and the Mixtap3 agent kit

The **AI agents** section of the selector offers Claude Code, Claude Desktop
and OpenCode. They are opt-in: nothing is installed unless you pick them.

```bash
mixtap3 components enable claude-code opencode --apply   # after installing
mixtap3 install --include claude-code                     # or at install time
```

## What picking an agent does

1. Installs the agent's package (`claude-code` and `claude-desktop` from the
   AUR, `opencode` from the official repositories).
2. Installs [Engram](https://github.com/Gentleman-Programming/engram), a
   persistent memory for AI agents: `engram-bin` from the AUR, or the latest
   GitHub release (checksum verified) in `~/.local/bin`.
3. Connects Engram's MCP server (`engram mcp --tools=agent`) to every selected
   agent, so the memory is there the first time you open it:
   - Claude Code: `engram setup claude-code` (MCP, plugin and hooks), falling
     back to `claude mcp add --scope user` and then to `~/.claude.json`.
   - OpenCode: `engram setup opencode`, falling back to `mcp.servers.engram`
     in `~/.config/opencode/opencode.json`.
   - Claude Desktop: `mcpServers.engram` in
     `~/.config/Claude/claude_desktop_config.json`.
4. Deploys the Mixtap3 agent kit (below).

Existing files are merged, never replaced: JSON keeps your other keys, your
own `model`/`agent` settings win, and the instructions live between
`<!-- mixtap3:begin -->` markers so the rest of your `CLAUDE.md` or
`AGENTS.md` is untouched. Every changed file is backed up in
`~/.mixtap3_backup/<timestamp>/ai/`. `mixtap3 update` redeploys the kit.

## The agent kit: Opus thinks, Sonnet builds, Haiku does

| Agent | Model | Role |
| --- | --- | --- |
| `mixtap3-orchestrator` | Opus | Main agent: plans, delegates, verifies. Does not edit files itself. |
| `mixtap3-architect` | Opus | Deep analysis: design, root causes, risky changes. Read-only. |
| `mixtap3-coder` | Sonnet | Writes and changes code, tests and docs. |
| `mixtap3-reviewer` | Sonnet | Reviews diffs and runs the checks. Read-only. |
| `mixtap3-scout` | Haiku | Finds and reads files and logs; answers with `path:line`. |
| `mixtap3-runner` | Haiku | Runs commands, tests, formatters; trivial mechanical edits. |

Skills (`mixtap3-*`): orchestration, components, installer, quickshell,
theming, hyprland, release, troubleshooting and memory (how to use Engram).

Where they go:

| | Claude Code / Claude Desktop | OpenCode |
| --- | --- | --- |
| Agents | `~/.claude/agents/mixtap3-*.md` | `~/.config/opencode/agents/mixtap3-*.md` (orchestrator as primary agent, the rest as subagents, mapped to free OpenCode models by tier: Opus → Muse Ember 1.1 Free, Sonnet → DeepSeek V4.1 Flash Free, Haiku → Nemotron 3.5 Lightning Free) |
| Skills | `~/.claude/skills/mixtap3-*` | read from `~/.claude/skills`, or `~/.config/opencode/skills` when Claude is not selected |
| Instructions | `~/.claude/CLAUDE.md` | `~/.config/opencode/AGENTS.md` |
| Default agent | `"agent": "mixtap3-orchestrator"`, `"model": "opus"` in `~/.claude/settings.json` when you had not set them | pick `mixtap3-orchestrator` with Tab |

To stop starting Claude Code as the orchestrator, remove the `agent` key from
`~/.claude/settings.json`, or run one session with `claude --agent <other>`.

## For contributors

The same kit lives in the repository: `.claude/agents`, `.claude/skills`,
`.claude/settings.json` (the project starts as the orchestrator on Opus),
`CLAUDE.md` (repository guide) and `ai/instructions.md` (the block deployed
to users). Agent and skill names must start with `mixtap3-` to be deployed.
