# Ideas board

An opt-in Kanban window in the Quickshell shell. You write down ideas, hand any
card to an installed AI agent CLI, which first generates a plan, and once you
accept the plan, implements it.

## Enable

```bash
mixtap3 components enable ideas --apply
```

or add `+ideas` to `~/.config/mixtap3/preferences.conf`. The component has no
packages: it needs at least one supported agent CLI (enable `claude-code` or
`opencode`, or install `codex` / `gemini` yourself). Without an agent the board
opens with a hint instead of the Generate button.

Open it with `CTRL + ALT + I`, the launcher ("Ideas") or
`qs ipc call widgets toggle ideas`.

## Workflow

Columns: **Ideas** (`todo`), **Plan**, **Accepted**, **Rejected**, **Done**.

1. **New idea**: title, notes, the project directory the agent works in
   (default `$HOME`) and the agent.
2. **Generate plan** runs the agent in the project directory in a read-only /
   planning mode. When it finishes the card moves to **Plan**.
3. Read the plan, then **Accept**, **Reject** or **Re-plan** (with optional
   feedback, which is sent back to the agent together with the previous plan).
4. **Implement** on an accepted card runs the agent with the plan. On success the
   card moves to **Done** with the agent's summary.
5. Rejected cards can be re-planned with feedback or sent **Back to ideas**.

A running card shows its phase and can be cancelled. If the agent fails, the
card keeps its column and shows the error; the log tail is in the detail panel.

## Agents and permission modes

| Agent | Plan | Implement |
| --- | --- | --- |
| `claude` | `claude -p <prompt> --permission-mode plan` | `claude -p <prompt> --permission-mode acceptEdits` |
| `opencode` | `opencode run --agent plan <prompt>` | `opencode run --agent build <prompt>` |
| `codex` | `codex exec --sandbox read-only <prompt>` | `codex exec --full-auto <prompt>` |
| `gemini` | `gemini -p <prompt>` | `gemini -p <prompt> --approval-mode auto_edit` |

Commands are always argument arrays; the prompt is a single argument and never
goes through a shell. Agents are listed in `AGENTS` in
`~/.config/quickshell/Modules/Ideas/scripts/mixtap3_ideas.py`.

> **Security.** Implementing lets the agent edit files (and, depending on the
> agent, run commands) in the directory you chose, without asking. Pick the
> directory carefully, prefer a git repository so you can review the diff, and
> read the plan before accepting it. Planning is requested in a read-only mode,
> but `gemini` has no read-only flag, so its plan phase relies on the prompt.

## Data

`~/.local/share/mixtap3/ideas/` (override with `MIXTAP3_IDEAS_DIR`), directory
mode 0700, files 0600:

- `board.json`: all cards, written atomically under a lock.
- `logs/<id>-plan.log`, `logs/<id>-implement.log`: agent output.

The helper can also be used from a terminal:
`python3 ~/.config/quickshell/Modules/Ideas/scripts/mixtap3_ideas.py list`
(commands: `list agents add edit delete move plan implement cancel log`).
