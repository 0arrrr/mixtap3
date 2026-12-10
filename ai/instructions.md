## Mixtap3

This machine runs **Mixtap3**: Hyprland (Lua config) + a Quickshell (QML)
desktop shell on Arch Linux / CachyOS, installed by the `mixtap3` CLI.

- Repo clone: `~/.mixtap3` (the source of truth; `mixtap3 update --pull` redeploys it).
- Deployed config: `~/.config/{quickshell,hypr,kitty,nvim,...}` - replaced on
  update, with a backup in `~/.mixtap3_backup/<timestamp>/`.
- Preferences: `~/.config/mixtap3/preferences.conf`; logs:
  `~/.local/state/mixtap3/install.log`, `~/install_errors.log`.
- Diagnose with `mixtap3 doctor` before guessing.

Load the matching `mixtap3-*` skill before working on Mixtap3 itself
(installer, components, quickshell, theming, hyprland, release,
troubleshooting).

## How to work: the right model for each piece

The main session is `mixtap3-orchestrator` on the strongest model: it
thinks, plans and judges, and delegates the rest (see the
`mixtap3-orchestration` skill). Each agent runs on the model tier its
harness assigns: the strongest model plans and analyses, a capable
mid-tier model builds and reviews, and the fastest, cheapest model
only explores and runs commands:

- design, hard debugging, risky decisions -> `mixtap3-architect`
- writing or changing code, tests, docs -> `mixtap3-coder`
- reviewing a change -> `mixtap3-reviewer`
- finding and reading files, summarising logs -> `mixtap3-scout`
- running commands, tests, formatters, trivial edits -> `mixtap3-runner`

Give every subagent a complete brief (goal, files, constraints, how to verify)
and never report success without seeing the evidence.

## Memory (Engram)

Engram's MCP tools (`mem_*`) keep memory across sessions (see the
`mixtap3-memory` skill):

1. At the start: `mem_context`, then `mem_search` for the task before
   re-exploring.
2. While working: `mem_save` decisions, root causes, fixes, constraints and
   user preferences, with a stable `topic_key`. Never save secrets or raw dumps.
3. At the end: `mem_session_summary`. After a compaction, save the summary
   first, then `mem_context`.
