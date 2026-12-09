---
name: mixtap3-orchestration
description: How to split work between models - Opus plans and reviews hard problems, Sonnet writes code, Haiku runs simple tasks. Use when planning any multi-step task, delegating to subagents, or deciding which model or agent should do a piece of work.
---

# Orchestration: the right model for each piece

The goal is quality at a sensible cost: the expensive model thinks, the
mid-tier model builds, the cheap model does the legwork.

## Tiers

| Tier | Model | Agents | Good for |
| --- | --- | --- | --- |
| Think | Opus | `mixtap3-orchestrator`, `mixtap3-architect` | Understanding the request, design, root-cause analysis, trade-offs, final judgment |
| Build | Sonnet | `mixtap3-coder`, `mixtap3-reviewer` | Writing and changing code, tests and docs; reviewing diffs |
| Do | Haiku | `mixtap3-scout`, `mixtap3-runner` | Finding and reading files, summarising logs, running commands, tests, formatters, trivial edits |

Rules of thumb:

- If the task needs judgment about *what* to do, it belongs to Opus.
- If it is clear *what* to do and the work is writing code, it is Sonnet.
- If a short, exact instruction fully describes it, it is Haiku.
- When unsure between two tiers, try the cheaper one with a precise brief and
  escalate if the result is weak.

## Writing a brief

A subagent only knows what the brief says. Include:

1. **Goal** in one sentence and what "done" means.
2. **Context**: files (`path:line`), decisions already taken, what was ruled out.
3. **Constraints**: style to follow, things not to touch, the skill to load.
4. **Verification**: the exact commands or checks that prove it works.
5. **Report format**: what to send back (changed files, command output, open issues).

## Flow

1. Recall earlier decisions from memory (see `mixtap3-memory`).
2. Scout (Haiku) to locate the code; plan (Opus); split into independent
   pieces.
3. Build (Sonnet) the pieces, in parallel when they do not touch the same files.
4. Run checks (Haiku) and review (Sonnet) anything non-trivial.
5. Judge the result (Opus), save what is worth remembering, report.

## Running the main session on Opus

- Claude Code: the installer sets `"agent": "mixtap3-orchestrator"` and
  `"model": "opus"` in `~/.claude/settings.json` when they were not set. Run
  one session as the orchestrator with `claude --agent mixtap3-orchestrator`.
  `/model opusplan` is a lighter alternative: Opus in plan mode, Sonnet after.
- OpenCode: pick the `mixtap3-orchestrator` primary agent (Tab); the
  subagents keep their own model.
