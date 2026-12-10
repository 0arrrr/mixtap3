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
   (an absolute path; leave it empty to use a private scratch folder,
   `~/.local/share/mixtap3/ideas/work/<id>`, instead of your home directory) and the agent.
2. **Generate plan** runs the agent in the project directory in a read-only /
   planning mode. When it finishes the card moves to **Plan**.
3. Read the plan, then **Accept**, **Reject** or **Re-plan** (with optional
   feedback, which is sent back to the agent together with the previous plan).
4. **Implement** on an accepted card runs the agent with the plan. On success the
   card moves to **Done** with the agent's summary.
5. Rejected cards can be re-planned with feedback or sent **Back to ideas**.

A running card shows its phase and can be cancelled. If the agent fails, the
card keeps its column and shows the error; the log tail is in the detail panel.

### Fresh install evaluation

Every plan also says whether the change can become part of a fresh Mixtap3
installation. The plan prompt asks for three trailer lines at the very end of
the agent's answer:

```
INSTALL_EVALUATION: installable (or not-installable)
INSTALL_REASON: <one short line>
INSTALL_FILES: <comma-separated paths>
```

Paths are relative to the repository root and restricted to what a fresh install
consumes (`config/`, `home/`, `lib/`, `cli/`, the installer scripts, the package
lists, the Cargo files, `etc/sddm.conf`, `ai/instructions.md`, the Mixtap3 agent
kit and `os/cachyos-install.sh`). A new `config/<dir>/` or `home/<file>` only
counts when the plan also updates `config/quickshell/components.tsv` to map it.
A malformed trailer never blocks the plan: the card then reads *not installable*.
The three lines are removed from the stored plan and shown under **Instalación
desde cero** in the detail panel.

An installable card can be marked **Guardar en instalación** (or
`save-install <id> on`). The next successful implementation then copies the
listed files from the working directory into the Mixtap3 checkout and commits
them there, so the next install from this checkout includes them. The card shows
*Guardando…* while that runs and *Guardado ✓ commit <hash>* (or an error)
afterwards.

Promotion:

- copies the listed files, preserving modes (so `bootstrap.sh` stays
  executable); a listed file that exists in the checkout but not in the working
  directory is deleted;
- commits with `git commit-tree` and `update-ref` under its own lock and a
  temporary index, so unrelated staged changes are left alone. Hooks and commit
  signing are bypassed: it is an automated commit, and a hook failure would
  leave the files copied but uncommitted;
- refuses to start when the checkout is not the Mixtap3 git repository, a
  `config/` or `home/` file is not covered by `config/quickshell/components.tsv`,
  or a listed file is missing, not a regular file, or escapes the working
  directory. Nothing is written in those cases.

The repository is `MIXTAP3_IDEAS_REPO`, then `MIXTAP3_REPO`, then the path in
`~/.config/mixtap3/repo` (or `$XDG_CONFIG_HOME/mixtap3/repo`), then
`~/.mixtap3`. Tests and experiments should set `MIXTAP3_IDEAS_REPO` so they
never touch the real checkout.

### Drag and drop

Cards can also be dragged between columns, which runs the same step as the
detail-panel buttons:

- **Ideas → Plan** generates a plan (or just moves the card when it already has
  one).
- **Plan → Accepted** accepts the plan.
- **Accepted → Done** implements the plan.
- **Rejected** accepts a card from any column; **Ideas** puts it back.

An invalid drop — for example Done from a card that is not Accepted, or a
column the card is already in — snaps back without changing anything. Running
cards cannot be dragged. The buttons in the detail panel keep working.

Each column has a colour dot and its cards use a matching accent derived from
the theme accent: **Ideas** uses the accent itself, later columns rotate the
hue around it and **Rejected** uses the complementary colour. Cards show a
result pill when they have an implementation outcome: a green **Implemented**
for a successful run and **Failed** when it failed. A failed implementation
stays in **Accepted**, where the pill makes it visible.

## Language and Markdown preview

The **Idioma / Language** selector (next to the agent) picks the language the
agent answers in: Spanish (`es`, the default) or English (`en`). It is stored on
the card (`language`, also `--language es|en` on `add`, `edit`, `plan` and
`implement`) and appended to every plan, re-plan and implement prompt, together
with the request to format the answer as GitHub-flavored Markdown. Cards
without a language use Spanish.

The plan and the result are rendered as Markdown (headings, lists, code blocks,
tables, links that open in your browser). The **Vista previa / Texto** button
above the plan switches between the rendered view and the raw text.

## Agents and permission modes

| Agent | Plan | Implement |
| --- | --- | --- |
| `claude` | `claude -p <prompt> --output-format json --permission-mode plan` | `claude -p <prompt> --output-format json --permission-mode acceptEdits` |
| `opencode` | `opencode run --agent plan <prompt>` | `opencode run --agent build <prompt>` |
| `codex` | `codex exec --sandbox read-only --skip-git-repo-check --output-last-message <file> <prompt>` | `codex exec --sandbox workspace-write --skip-git-repo-check --output-last-message <file> <prompt>` |
| `gemini` | `gemini -p <prompt>` | `gemini -p <prompt> --approval-mode auto_edit` |

The stored plan or summary is the agent's final message only: the `result`
field for Claude, the output file for Codex, stdout otherwise, with ANSI escape
codes removed. stderr is kept apart in the `.err.log` file and never ends up in
a plan.

Headless Claude cannot approve `ExitPlanMode`, so the plan prompt asks it to
write the plan as its final message. In `acceptEdits` mode Claude can edit
files but its Bash tool is denied unless you allow it. To give an agent extra
arguments, set `MIXTAP3_IDEAS_<AGENT>_ARGS` (for example
`MIXTAP3_IDEAS_CLAUDE_ARGS="--allowedTools 'Bash(git *)' 'Bash(npm test)'"`) in
the environment of the shell. The value is split with shell quoting rules into
an argument list and appended to the command; it is never run through a shell.

Commands are always argument arrays; the prompt is a single argument and never
goes through a shell. Agents are listed in `AGENTS` in
`~/.config/quickshell/Modules/Ideas/scripts/mixtap3_ideas.py`.

> **Security.** Implementing lets the agent edit files (and, depending on the
> agent, run commands) in the directory you chose, without asking. Pick the
> directory carefully, prefer a git repository so you can review the diff, and
> read the plan before accepting it. Planning is requested in a read-only mode,
> but Gemini has no read-only flag, so its plan phase relies on the prompt.

## Data

`~/.local/share/mixtap3/ideas/` (override with `MIXTAP3_IDEAS_DIR`), directory
mode 0700, files 0600:

- `board.json`: all cards, written atomically under a lock.
- `board.json.bak`: the previous version, used if `board.json` is damaged.
- `logs/<id>-<plan|implement>.log` (stdout), `.err.log` (stderr) and `.out`
  (Codex output file).
- `work/<id>`: scratch folder for cards without a project directory. It is never
  deleted automatically, since an implementation may have written files there.

The helper can also be used from a terminal:
`python3 ~/.config/quickshell/Modules/Ideas/scripts/mixtap3_ideas.py list`
(commands: `list agents add edit delete move plan implement cancel log save-install`).
