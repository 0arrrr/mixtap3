---
name: mixtap3-memory
description: How to use Engram persistent memory (MCP tools mem_*) across sessions - what to recall before working, what to save after, and how to name topics. Use at the start and end of any non-trivial task, after a context compaction, or when the user refers to earlier work.
---

# Persistent memory with Engram

Engram is installed by Mixtap3 with every AI agent and exposed as an MCP
server (`engram mcp`). Its tools start with `mem_`.

## Start of a task

1. `mem_current_project` to know which project the memory is scoped to.
2. `mem_context` for recent sessions, then `mem_search` with the task's key
   words before exploring the code again.
3. Drill down only when needed: `mem_timeline` -> `mem_get_observation`.

## While working

Save with `mem_save` when something is worth knowing next time:

- decisions and their reasons ("chose X over Y because ...");
- root causes of bugs and how they were fixed;
- constraints and gotchas (commands that must run as a normal user, files
  that are generated, ...);
- user preferences about how they like to work.

Do not save raw command output, whole files or anything secret (tokens,
passwords, private keys).

Use a stable `topic_key` per subject (for example
`mixtap3/installer/logo-screen`) so later saves update the same topic
instead of piling up duplicates.

## End of a task and compaction

- Finish with `mem_session_summary`: goal, what changed, what is pending.
- After a compaction or a reset, save the summary first, then call
  `mem_context` to continue.
