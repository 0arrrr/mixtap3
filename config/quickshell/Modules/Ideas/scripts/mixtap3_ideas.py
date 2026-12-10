#!/usr/bin/env python3
"""Backend of the Mixtap3 Ideas board.

Every command prints exactly one JSON object on stdout. Failures print
{"ok": false, "error": "..."} and exit with status 1 (2 for bad arguments).

The board lives in ~/.local/share/mixtap3/ideas/board.json (override the
directory with MIXTAP3_IDEAS_DIR) and the agent output in logs/<id>-<phase>.log.
Every write happens under an flock, so the UI and the background workers never
overwrite each other. Files are private (0600, directories 0700).

`plan` and `implement` start a detached worker (`_worker`, hidden) that runs
the agent CLI with an argument array (never a shell string), stores the final
output on the card and moves it to the next column.
"""

import argparse
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid

sys.dont_write_bytecode = True

BOARD_VERSION = 1
STATUSES = ("todo", "plan", "accepted", "rejected", "done")
PHASES = {"plan": "planning", "implement": "implementing"}
STARTING_GRACE = 30  # seconds a card may wait for its worker to record a pid
HISTORY_LIMIT = 50
LOG_TAIL_BYTES = 20000
KILL_WAIT = 3.0  # seconds between SIGTERM and SIGKILL
ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")

LANGUAGES = {"es": "Spanish", "en": "English"}
DEFAULT_LANGUAGE = "es"
LANGUAGE_TAIL = (
    "Write your entire answer in {language}. "
    "Format it as GitHub-flavored Markdown (headings, lists, fenced code blocks, tables)."
)

PLAN_TAIL = (
    "Write the complete plan as your final message. Do not call ExitPlanMode.\n\n"
    "At the very end of your answer, with no prose after it, add exactly these three lines, "
    "in this order, not inside a code fence:\n"
    "INSTALL_EVALUATION: installable (or not-installable)\n"
    "INSTALL_REASON: <one short line>\n"
    "INSTALL_FILES: <comma-separated paths>\n"
    "Paths are relative to the Mixtap3 repository root (not to the working directory), "
    "using `/`, no `./` prefix. List INSTALL_FILES only when the evaluation is installable, "
    "and only files that a fresh Mixtap3 installation actually consumes: config/…, home/…, "
    "lib/…, cli/…, packages.txt, packages-aur.txt, bootstrap.sh, install.sh, update.sh, "
    "Cargo.toml, Cargo.lock, etc/sddm.conf, ai/instructions.md, .claude/agents/mixtap3-*.md, "
    ".claude/skills/mixtap3-*/…, os/cachyos-install.sh. A new config/<dir>/… or home/<file> "
    "only counts if the plan also updates config/quickshell/components.tsv to map it. "
    "If the change cannot fully become part of a fresh install, use not-installable and "
    "leave INSTALL_FILES: empty."
)
PLAN_PROMPT = (
    "Idea: {title}\n\n{notes}\n\n"
    "Produce a concise, step-by-step implementation plan. "
    "Do not modify any files. "
    + PLAN_TAIL
)
PLAN_FEEDBACK_PROMPT = (
    "Idea: {title}\n\n{notes}\n\n"
    "Previous plan:\n{plan}\n\n"
    "The user rejected or asked to revise it. Feedback: {feedback}\n\n"
    "Produce a concise, step-by-step implementation plan. "
    "Do not modify any files. "
    + PLAN_TAIL
)
IMPLEMENT_PROMPT = (
    "Idea: {title}\n\n{notes}\n\n"
    "Accepted plan:\n{plan}\n\n"
    "Implement this plan in the current directory. "
    "When finished, reply with a short summary of what you changed."
)

# One entry per agent CLI. `plan` and `implement` are argument arrays where
# "{prompt}" is replaced by the prompt (a single argv element) and
# "{output_file}" by a private file the agent writes its final message to.
# `output` says how the stored text is obtained: "text" (stdout), "claude-json"
# (the `result` field of --output-format json) or "file" (the output file).
# Extra arguments for an agent come from MIXTAP3_IDEAS_<ID>_ARGS (shlex).
AGENTS = {
    "claude": {
        "label": "Claude Code",
        "binary": "claude",
        "output": "claude-json",
        "plan": ["claude", "-p", "{prompt}", "--output-format", "json", "--permission-mode", "plan"],
        "implement": ["claude", "-p", "{prompt}", "--output-format", "json", "--permission-mode", "acceptEdits"],
    },
    "opencode": {
        "label": "OpenCode",
        "binary": "opencode",
        "output": "text",
        "plan": ["opencode", "run", "--agent", "plan", "{prompt}"],
        "implement": ["opencode", "run", "--agent", "build", "{prompt}"],
    },
    "codex": {
        "label": "Codex",
        "binary": "codex",
        "output": "file",
        "plan": [
            "codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check",
            "--output-last-message", "{output_file}", "{prompt}",
        ],
        "implement": [
            "codex", "exec", "--sandbox", "workspace-write", "--skip-git-repo-check",
            "--output-last-message", "{output_file}", "{prompt}",
        ],
    },
    "gemini": {
        "label": "Gemini CLI",
        "binary": "gemini",
        "output": "text",
        "plan": ["gemini", "-p", "{prompt}"],
        "implement": ["gemini", "-p", "{prompt}", "--approval-mode", "auto_edit"],
    },
}


class IdeasError(Exception):
    pass


def now():
    return int(time.time())


def ideas_dir():
    path = os.environ.get("MIXTAP3_IDEAS_DIR")
    if not path:
        path = os.path.join(os.path.expanduser("~"), ".local", "share", "mixtap3", "ideas")
    return path


def board_path():
    return os.path.join(ideas_dir(), "board.json")


def logs_dir():
    return os.path.join(ideas_dir(), "logs")


def log_path(card_id, command):
    return os.path.join(logs_dir(), f"{card_id}-{command}.log")


def err_path(card_id, command):
    return os.path.join(logs_dir(), f"{card_id}-{command}.err.log")


def out_path(card_id, command):
    return os.path.join(logs_dir(), f"{card_id}-{command}.out")


def scratch_dir(card_id):
    path = os.path.join(ideas_dir(), "work", card_id)
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def ensure_dirs():
    os.makedirs(ideas_dir(), mode=0o700, exist_ok=True)
    os.makedirs(logs_dir(), mode=0o700, exist_ok=True)
    for path in (ideas_dir(), logs_dir()):
        os.chmod(path, 0o700)


# ---------------------------------------------------------------- agents

def installed_agents():
    return [
        {"id": key, "label": spec["label"]}
        for key, spec in AGENTS.items()
        if shutil.which(spec["binary"])
    ]


def extra_args(agent):
    """User supplied extra arguments (MIXTAP3_IDEAS_<AGENT>_ARGS), as a list."""
    raw = os.environ.get(f"MIXTAP3_IDEAS_{agent.upper()}_ARGS", "")
    try:
        return shlex.split(raw)
    except ValueError as exc:
        raise IdeasError(f"Bad MIXTAP3_IDEAS_{agent.upper()}_ARGS: {exc}") from exc


def build_command(agent, command, prompt, output_file=""):
    """Argument array for `command` ("plan" or "implement") of `agent`."""
    spec = AGENTS.get(agent)
    if spec is None:
        raise IdeasError(f"Unknown agent: {agent}")
    values = {"{prompt}": prompt, "{output_file}": output_file}
    return [values.get(part, part) for part in spec[command]] + extra_args(agent)


def strip_ansi(text):
    return ANSI_RE.sub("", text)


# ------------------------------------------------------ install evaluation

# Files a fresh Mixtap3 installation consumes verbatim. Anything else must
# live under one of the install directories below (or the agent kit paths).
INSTALL_EXACT_PATHS = {
    "packages.txt",
    "packages-aur.txt",
    "bootstrap.sh",
    "install.sh",
    "update.sh",
    "Cargo.toml",
    "Cargo.lock",
    "etc/sddm.conf",
    "ai/instructions.md",
    "os/cachyos-install.sh",
}
INSTALL_DIRS = ("config", "home", "lib", "cli")
INSTALL_DEFAULTS = {
    "install_eval": "",
    "install_reason": "",
    "install_files": [],
    "save_for_install": False,
    "install_status": "",
    "install_commit": "",
    "install_error": "",
    "install_token": None,
}


def install_path_allowed(rel):
    """True when `rel` is a repository path a fresh install would consume."""
    if not isinstance(rel, str) or not rel:
        return False
    if rel.startswith("/") or "\\" in rel or "~" in rel or rel.endswith("/"):
        return False
    parts = rel.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    if rel in INSTALL_EXACT_PATHS:
        return True
    if parts[0] in INSTALL_DIRS:
        return True
    if parts[0] == ".claude" and len(parts) >= 3 and parts[1] == "agents":
        return len(parts) == 3 and parts[2].startswith("mixtap3-") and parts[2].endswith(".md")
    if parts[0] == ".claude" and len(parts) >= 4 and parts[1] == "skills":
        return parts[2].startswith("mixtap3-")
    return False


def parse_install_trailer(output):
    """Split the optional install trailer off the agent's final message.

    Returns (clean_output, evaluation, reason, files). A malformed trailer
    never blocks the plan: it degrades to not-installable with an empty file
    list and the plan text without those three lines."""
    text = output if isinstance(output, str) else ""
    lines = text.rstrip().splitlines()
    if len(lines) < 3:
        return text, "", "", []
    tail = lines[-3:]
    if not (
        tail[0].startswith("INSTALL_EVALUATION:")
        and tail[1].startswith("INSTALL_REASON:")
        and tail[2].startswith("INSTALL_FILES:")
    ):
        return text, "", "", []
    clean = "\n".join(lines[:-3]).rstrip()
    evaluation = tail[0].split(":", 1)[1].strip().lower()
    reason = tail[1].split(":", 1)[1].strip()[:200]
    raw_files = tail[2].split(":", 1)[1].strip()
    files = []
    for part in raw_files.split(","):
        part = part.strip()
        if part and part not in files:
            files.append(part)
    detail = ""
    if evaluation == "not-installable":
        return clean, "not-installable", reason, []
    if evaluation != "installable":
        detail = "unknown evaluation"
    elif not files:
        detail = "no files listed"
    elif len(files) > 50:
        detail = "too many files"
    elif any(len(path) > 300 for path in files):
        detail = "file path too long"
    elif not all(install_path_allowed(path) for path in files):
        bad = next(path for path in files if not install_path_allowed(path))
        detail = f"invalid path: {bad}"
    else:
        return clean, "installable", reason, files
    if reason and detail:
        reason = f"{reason} [{detail}]"[:200]
    else:
        reason = (reason or detail)[:200]
    return clean, "not-installable", reason, []


def install_plan_valid(card):
    """Re-check a card's stored evaluation before promoting it."""
    files = card.get("install_files") or []
    return (
        card.get("install_eval") == "installable"
        and isinstance(files, list)
        and bool(files)
        and len(files) <= 50
        and all(
            isinstance(path, str) and len(path) <= 300 and install_path_allowed(path)
            for path in files
        )
    )


def clear_install_fields(card):
    for key, value in INSTALL_DEFAULTS.items():
        card[key] = list(value) if isinstance(value, list) else value


def clear_install_results(card):
    card["install_status"] = ""
    card["install_commit"] = ""
    card["install_error"] = ""
    card["install_token"] = None


# ----------------------------------------------------------------- board

def empty_board():
    return {"version": BOARD_VERSION, "cards": []}


def load_json(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("cards"), list):
        raise ValueError("malformed board")
    return data


def read_board():
    try:
        return load_json(board_path())
    except FileNotFoundError:
        return empty_board()
    except (OSError, ValueError) as exc:
        try:
            return load_json(board_path() + ".bak")
        except (OSError, ValueError):
            raise IdeasError(f"Cannot read the board: {exc}") from exc


def write_board(data):
    ensure_dirs()
    fd, tmp = tempfile.mkstemp(dir=ideas_dir(), prefix=".board-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        if os.path.exists(board_path()):
            # Keep the previous version, replaced atomically as well.
            bak_tmp = tmp + ".bak"
            shutil.copyfile(board_path(), bak_tmp)
            os.chmod(bak_tmp, 0o600)
            os.replace(bak_tmp, board_path() + ".bak")
        os.replace(tmp, board_path())
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


@contextlib.contextmanager
def locked_board():
    """Exclusive lock around load -> mutate -> save of the board."""
    ensure_dirs()
    lock_fd = os.open(os.path.join(ideas_dir(), "board.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        data = read_board()
        before = json.dumps(data, sort_keys=True)
        yield data
        if json.dumps(data, sort_keys=True) != before:
            write_board(data)
    finally:
        os.close(lock_fd)


def find_card(data, card_id):
    for card in data["cards"]:
        if card.get("id") == card_id:
            return card
    raise IdeasError(f"No idea with id {card_id}")


def record(card, new_status, note=""):
    old = card.get("status")
    if old != new_status:
        card["status"] = new_status
        card.setdefault("history", []).append({"at": now(), "from": old, "to": new_status, "note": note})
        del card["history"][:-HISTORY_LIMIT]
    card["updated"] = now()


def proc_start(pid):
    """Start time of a process in clock ticks (/proc/<pid>/stat field 22)."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return int(handle.read().rsplit(")", 1)[1].split()[19])
    except (OSError, IndexError, ValueError):
        return None


def pid_alive(pid, start=None):
    """True while `pid` is a live process; with `start`, the same process."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except (OSError, OverflowError, ValueError):
        return False
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            fields = handle.read().rsplit(")", 1)[1].split()
        if fields[0] == "Z":
            return False  # zombie
        if start is not None and int(fields[19]) != start:
            return False  # the pid was reused
    except (OSError, IndexError, ValueError):
        pass
    return True


def clear_stale(data):
    """Drop `running` on cards whose worker died. True when something changed."""
    changed = False
    for card in data["cards"]:
        if not card.get("running"):
            continue
        pid = card.get("pid")
        if pid:
            stale = not pid_alive(pid, card.get("pid_start"))
        else:
            stale = now() - card.get("started", card.get("updated", 0)) > STARTING_GRACE
        if stale:
            if card.get("last_phase") == "implement":
                card["outcome"] = "error"
            card["running"] = None
            card["pid"] = None
            card["pid_start"] = None
            card["run_id"] = None
            card["error"] = card.get("error") or "The agent stopped unexpectedly"
            card["updated"] = now()
            changed = True
    return changed


def check_workdir(path):
    if not path:
        return ""  # a private scratch folder is used when the card runs
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        raise IdeasError(f"The directory must be an absolute path: {path}")
    path = os.path.normpath(path)
    if not os.path.isdir(path):
        raise IdeasError(f"Directory does not exist: {path}")
    return path


def check_agent(agent):
    if agent and agent not in AGENTS:
        raise IdeasError(f"Unknown agent: {agent}")
    return agent or ""


def check_status(status):
    if status not in STATUSES:
        raise IdeasError(f"Unknown status: {status} (use {', '.join(STATUSES)})")
    return status


# -------------------------------------------------------------- commands

def cmd_list(_args):
    with locked_board() as data:
        clear_stale(data)
        cards = sorted(data["cards"], key=lambda c: c.get("created", 0))
    return {"ok": True, "cards": cards}


def cmd_agents(_args):
    return {"ok": True, "agents": installed_agents()}


def default_agent():
    found = installed_agents()
    return found[0]["id"] if found else ""


def cmd_add(args):
    title = (args.title or "").strip()
    if not title:
        raise IdeasError("The idea needs a title")
    card = {
        "id": uuid.uuid4().hex[:8],
        "title": title,
        "notes": args.notes or "",
        "workdir": check_workdir(args.workdir),
        "agent": check_agent(args.agent) or default_agent(),
        "language": args.language or DEFAULT_LANGUAGE,
        "status": "todo",
        "plan": "",
        "result": "",
        "error": "",
        "outcome": "",
        "running": None,
        "pid": None,
        "created": now(),
        "updated": now(),
        "history": [],
    }
    card.update({key: list(value) if isinstance(value, list) else value for key, value in INSTALL_DEFAULTS.items()})
    card["history"].append({"at": card["created"], "from": None, "to": "todo", "note": "created"})
    with locked_board() as data:
        data["cards"].append(card)
    return {"ok": True, "card": card}


def cmd_edit(args):
    with locked_board() as data:
        card = find_card(data, args.id)
        if card.get("running"):
            raise IdeasError("The idea is running; cancel it first")
        if args.title is not None:
            if not args.title.strip():
                raise IdeasError("The idea needs a title")
            card["title"] = args.title.strip()
        if args.notes is not None:
            card["notes"] = args.notes
        if args.workdir is not None:
            new_workdir = check_workdir(args.workdir)
            if new_workdir != card.get("workdir", ""):
                clear_install_fields(card)
            card["workdir"] = new_workdir
        if args.agent is not None:
            card["agent"] = check_agent(args.agent)
        if args.language is not None:
            card["language"] = args.language
        card["updated"] = now()
    return {"ok": True, "card": card}


def kill_group(pid, start=None):
    """SIGTERM the worker's process group, SIGKILL it after KILL_WAIT seconds.

    Does nothing when the pid now belongs to another process."""
    if not pid or (start is not None and proc_start(pid) != start):
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        except OSError:
            with contextlib.suppress(OSError):
                os.kill(pid, sig)
        deadline = time.monotonic() + (KILL_WAIT if sig == signal.SIGTERM else 0)
        while time.monotonic() < deadline:
            if not pid_alive(pid, start):
                return
            time.sleep(0.05)
        if not pid_alive(pid, start):
            return


def cmd_delete(args):
    with locked_board() as data:
        card = find_card(data, args.id)
        victim = (card.get("pid"), card.get("pid_start")) if card.get("running") else None
        data["cards"].remove(card)
    if victim:
        kill_group(*victim)
    for command in PHASES:
        for path in (log_path(args.id, command), err_path(args.id, command), out_path(args.id, command)):
            with contextlib.suppress(OSError):
                os.unlink(path)
    return {"ok": True}


def cmd_move(args):
    target = check_status(args.status)
    with locked_board() as data:
        card = find_card(data, args.id)
        if card.get("running"):
            raise IdeasError("The idea is running; cancel it first")
        if card["status"] == target:
            raise IdeasError(f"The idea is already in {target}")
        if target in ("plan", "accepted") and not card.get("plan"):
            raise IdeasError("The idea has no plan yet; generate one first")
        record(card, target, "moved")
        if target == "todo":
            card["error"] = ""
            clear_install_fields(card)
    return {"ok": True, "card": card}


def cmd_save_install(args):
    with locked_board() as data:
        card = find_card(data, args.id)
        if card.get("running"):
            raise IdeasError("The idea is running; cancel it first")
        if args.state == "on":
            if card.get("install_eval") != "installable":
                raise IdeasError("The plan is not installable")
            if card.get("status") == "done":
                raise IdeasError("The idea is already done")
            card["save_for_install"] = True
        else:
            card["save_for_install"] = False
        card["updated"] = now()
    return {"ok": True, "card": card}


def start_worker(card_id, command, run_id):
    """Launch the detached worker; returns its Popen (not waited for)."""
    return subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "_worker", card_id, command, run_id],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )


def private_file(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.close(fd)


def begin(args, command, allowed):
    with locked_board() as data:
        clear_stale(data)
        card = find_card(data, args.id)
        if card.get("running"):
            raise IdeasError("The idea is already running")
        if card["status"] not in allowed:
            raise IdeasError(f"Cannot {command} an idea in {card['status']}")
        if command == "implement" and not card.get("plan"):
            raise IdeasError("The idea has no plan to implement")
        agent = check_agent(args.agent) or card.get("agent") or default_agent()
        if not agent:
            raise IdeasError("No AI agent is installed (enable Claude Code or OpenCode)")
        if not shutil.which(AGENTS[agent]["binary"]):
            raise IdeasError(f"{AGENTS[agent]['label']} is not installed")
        check_workdir(card.get("workdir"))
        if args.language:
            card["language"] = args.language
        extra_args(agent)  # validate the user's extra arguments early
        run_id = uuid.uuid4().hex
        card.update(
            agent=agent,
            running=PHASES[command],
            pid=None,
            pid_start=None,
            run_id=run_id,
            error="",
            outcome="",
            started=now(),
            last_phase=command,
        )
        if command == "plan":
            # A new plan invalidates the previous install evaluation, whatever
            # its outcome; this also resets the opt-in.
            clear_install_fields(card)
        else:
            # Implementation keeps the accepted evaluation and the opt-in, but
            # discards the result of any previous promotion.
            clear_install_results(card)
        if command == "plan":
            card["feedback"] = getattr(args, "feedback", None) or ""
        card["updated"] = now()
        # Fresh logs for this run, private from the first byte.
        ensure_dirs()
        for path in (log_path(card["id"], command), err_path(card["id"], command), out_path(card["id"], command)):
            private_file(path)
        try:
            start_worker(card["id"], command, run_id)
        except OSError as exc:
            card.update(running=None, run_id=None)
            raise IdeasError(f"Cannot start the worker: {exc}") from exc
    return {"ok": True, "card": card}


def cmd_plan(args):
    return begin(args, "plan", ("todo", "plan", "rejected", "accepted"))


def cmd_implement(args):
    return begin(args, "implement", ("accepted",))


def cmd_cancel(args):
    with locked_board() as data:
        card = find_card(data, args.id)
        if not card.get("running"):
            raise IdeasError("The idea is not running")
        victim = (card.get("pid"), card.get("pid_start"))
        if card.get("running") == PHASES["implement"]:
            card["outcome"] = "error"
        # Clearing run_id first makes a late worker ignore its own result.
        card.update(running=None, pid=None, pid_start=None, run_id=None, error="Cancelled", updated=now())
    kill_group(*victim)
    return {"ok": True, "card": card}


def read_tail(path, limit=LOG_TAIL_BYTES):
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - limit))
            return handle.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def cmd_log(args):
    with locked_board() as data:
        card = find_card(data, args.id)
    command = args.phase or card.get("last_phase") or "plan"
    return {
        "ok": True,
        "phase": command,
        "log": strip_ansi(read_tail(log_path(args.id, command))),
        "err": strip_ansi(read_tail(err_path(args.id, command))),
    }


# ---------------------------------------------------------------- worker

def finish(card_id, command, run_id, ok, output, error, source_root=""):
    """Store a worker's result. Returns a promotion snapshot (never copies)."""
    snapshot = None
    with locked_board() as data:
        try:
            card = find_card(data, card_id)
        except IdeasError:
            return None  # deleted meanwhile
        if card.get("running") != PHASES[command] or not run_id or card.get("run_id") != run_id:
            return None  # cancelled or replaced by a newer run
        card.update(running=None, pid=None, pid_start=None, run_id=None)
        # Only implementation has a meaningful outcome; a plan result does not.
        card["outcome"] = ("ok" if ok else "error") if command == "implement" else ""
        if ok:
            card["error"] = ""
            if command == "plan":
                clean, evaluation, reason, files = parse_install_trailer(output)
                card["plan"] = clean
                card["install_eval"] = evaluation
                card["install_reason"] = reason
                card["install_files"] = files
                card["save_for_install"] = False
                clear_install_results(card)
                record(card, "plan", "plan generated")
            else:
                card["result"] = output
                if card.get("save_for_install"):
                    if install_plan_valid(card):
                        card["install_status"] = "pending"
                        card["install_token"] = run_id
                        snapshot = {
                            "card_id": card_id,
                            "token": run_id,
                            "title": card.get("title", ""),
                            "source_root": source_root,
                            "files": list(card.get("install_files") or []),
                        }
                    else:
                        card["install_status"] = "error"
                        card["install_commit"] = ""
                        card["install_error"] = (
                            "The stored installation files are no longer valid; nothing was promoted."
                        )
                        card["install_token"] = None
                record(card, "done", "implemented")
        else:
            card["error"] = error
            card["updated"] = now()
    return snapshot


def read_text(path, limit=1 << 20):
    return read_tail(path, limit)


def extract_output(agent, card_id, command, stdout):
    """Final message of the agent, from stdout, its JSON envelope or a file.

    Returns (text, error); error is set when the agent reported a failure."""
    kind = AGENTS[agent].get("output", "text")
    text = stdout
    if kind == "claude-json":
        try:
            doc = json.loads(stdout)
            if isinstance(doc, list):  # verbose output: take the result event
                doc = next((d for d in reversed(doc) if isinstance(d, dict) and "result" in d), {})
            result = doc.get("result") if isinstance(doc, dict) else None
            if isinstance(result, str):
                if doc.get("is_error"):
                    return "", result
                text = result
        except ValueError:
            pass
    elif kind == "file":
        text = read_text(out_path(card_id, command)).strip() or stdout
    return strip_ansi(text).strip(), ""


def run_worker(card_id, command, run_id):
    """Run the agent for a card and store its outcome. Returns the exit code."""
    my_pid = os.getpid()
    with locked_board() as data:
        card = find_card(data, card_id)
        if card.get("running") != PHASES[command] or not run_id or card.get("run_id") != run_id:
            return 1  # superseded or cancelled before it started
        card["pid"] = my_pid
        card["pid_start"] = proc_start(my_pid)
        agent, workdir = card["agent"], card.get("workdir", "")
        title, notes, plan = card["title"], card.get("notes", ""), card.get("plan", "")
        feedback = card.get("feedback", "")
        language = card.get("language")
        if language not in LANGUAGES:
            language = DEFAULT_LANGUAGE
    if command == "plan":
        if feedback:
            prompt = PLAN_FEEDBACK_PROMPT.format(title=title, notes=notes, plan=plan or "(none)", feedback=feedback)
        else:
            prompt = PLAN_PROMPT.format(title=title, notes=notes)
    else:
        prompt = IMPLEMENT_PROMPT.format(title=title, notes=notes, plan=plan)
    prompt += "\n\n" + LANGUAGE_TAIL.format(language=LANGUAGES[language])
    try:
        if not workdir:
            workdir = scratch_dir(card_id)
        argv = build_command(agent, command, prompt, out_path(card_id, command))
        with open(log_path(card_id, command), "wb") as log, open(err_path(card_id, command), "wb") as err:
            proc = subprocess.run(
                argv, cwd=workdir, stdin=subprocess.DEVNULL, stdout=log, stderr=err, check=False
            )
        stdout = read_text(log_path(card_id, command))
        stderr = strip_ansi(read_text(err_path(card_id, command))).strip()
        output, agent_error = extract_output(agent, card_id, command, stdout)
        if proc.returncode == 0 and output and not agent_error:
            snapshot = finish(card_id, command, run_id, True, output, "", workdir)
            if snapshot:
                try:
                    commit, promote_error = promote_install_files(
                        install_repo_root(),
                        snapshot["source_root"],
                        snapshot["files"],
                        snapshot["card_id"],
                        snapshot["title"],
                    )
                except BaseException as exc:  # promotion must never fail the run
                    commit, promote_error = "", f"{exc.__class__.__name__}: {exc}"
                record_install_result(snapshot, commit, promote_error)
            return 0
        if agent_error:
            reason = agent_error
        elif proc.returncode:
            reason = f"The agent exited with status {proc.returncode}"
        else:
            reason = "The agent produced no output"
        tail = "\n".join((stderr or strip_ansi(stdout).strip()).splitlines()[-5:])
        finish(card_id, command, run_id, False, "", f"{reason}\n{tail}".strip())
    except (OSError, IdeasError) as exc:
        finish(card_id, command, run_id, False, "", f"Cannot run the agent: {exc}")
    return 1


def cmd_worker(args):
    sys.exit(run_worker(args.id, args.command, args.run_id))


# ------------------------------------------------------- install promotion

def install_repo_root():
    """Locate the Mixtap3 git checkout a fresh installation would come from."""
    env = os.environ.get("MIXTAP3_IDEAS_REPO") or os.environ.get("MIXTAP3_REPO")
    if env:
        return os.path.realpath(os.path.expanduser(env))
    config = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    marker = os.path.join(config, "mixtap3", "repo")
    try:
        with open(marker, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if line:
                    return os.path.realpath(os.path.expanduser(line))
    except OSError:
        pass
    return os.path.realpath(os.path.join(os.path.expanduser("~"), ".mixtap3"))


def run_git(repo, *args, env=None):
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, timeout=60, env=env
    )


def manifest_paths(repo):
    """Paths listed in column 5 (index 4) of a config/quickshell/components.tsv."""
    paths = set()
    try:
        with open(os.path.join(repo, "config", "quickshell", "components.tsv"), encoding="utf-8") as handle:
            for line in handle:
                if not line.strip() or line.startswith("#"):
                    continue
                columns = line.rstrip("\n").split("\t")
                if len(columns) < 5:
                    continue
                for rel in columns[4].split(","):
                    rel = rel.strip().rstrip("/")
                    if rel:
                        paths.add(rel)
    except OSError:
        pass
    return paths


def manifest_covers(rel, paths):
    return any(rel == base or rel.startswith(base + "/") for base in paths)


def _atomic_copy(src, dst):
    parent = os.path.dirname(dst)
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".mixtap3-promote-")
    os.close(fd)
    try:
        shutil.copy2(src, tmp)  # keeps the mode, including the executable bit
        os.replace(tmp, dst)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _backup_file(dst, rel, backup_root):
    if not os.path.lexists(dst):
        return False
    path = os.path.join(backup_root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copy2(dst, path, follow_symlinks=False)
    return True


def _restore_backup(dst, rel, backup_root):
    path = os.path.join(backup_root, *rel.split("/"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dst), prefix=".mixtap3-restore-")
    os.close(fd)
    try:
        shutil.copy2(path, tmp, follow_symlinks=False)
        os.replace(tmp, dst)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def _commit_subject(card_id, title):
    first = (title or "").strip().splitlines()
    first = first[0].strip() if first else ""
    subject = f"Ideas {card_id}: {first}" if first else f"Ideas {card_id}"
    return subject.strip()[:120]


def _commit_promotion(repo, gitdir, files, card_id, title):
    head_proc = run_git(repo, "rev-parse", "--verify", "HEAD")
    if head_proc.returncode != 0 or not head_proc.stdout.strip():
        return "", "repo has no HEAD"
    head = head_proc.stdout.strip()
    head_tree_proc = run_git(repo, "rev-parse", "HEAD^{tree}")
    if head_tree_proc.returncode != 0:
        return "", "repo has no HEAD"
    index_dir = tempfile.mkdtemp(dir=gitdir, prefix="mixtap3-ideas-index-")
    env = os.environ.copy()
    env["GIT_INDEX_FILE"] = os.path.join(index_dir, "index")
    try:
        if run_git(repo, "read-tree", "HEAD", env=env).returncode != 0:
            return "", "cannot read the repository index"
        added = run_git(repo, "add", "-A", "--", *files, env=env)
        if added.returncode != 0:
            return "", f"git add failed: {added.stderr.strip()}"
        tree_proc = run_git(repo, "write-tree", env=env)
        if tree_proc.returncode != 0:
            return "", "cannot write the repository tree"
        tree = tree_proc.stdout.strip()
        if tree == head_tree_proc.stdout.strip():
            short = run_git(repo, "rev-parse", "--short", "HEAD")
            return short.stdout.strip(), ""
        commit_env = env.copy()
        name = run_git(repo, "config", "--get", "user.name")
        email = run_git(repo, "config", "--get", "user.email")
        if (
            name.returncode != 0
            or email.returncode != 0
            or not name.stdout.strip()
            or not email.stdout.strip()
        ):
            commit_env.update(
                {
                    "GIT_AUTHOR_NAME": "Mixtap3 Ideas",
                    "GIT_AUTHOR_EMAIL": "ideas@mixtap3.invalid",
                    "GIT_COMMITTER_NAME": "Mixtap3 Ideas",
                    "GIT_COMMITTER_EMAIL": "ideas@mixtap3.invalid",
                }
            )
        body = "Promoted from the Ideas board after successful implementation.\n\nFiles:\n" + "\n".join(
            f"- {rel}" for rel in files
        )
        commit = subprocess.run(
            [
                "git",
                "commit-tree",
                tree,
                "-p",
                head,
                "-m",
                _commit_subject(card_id, title),
                "-m",
                body,
            ],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=60,
            env=commit_env,
        )
        if commit.returncode != 0:
            return "", f"commit failed: {commit.stderr.strip()}"
        new_head = commit.stdout.strip()
        update = run_git(repo, "update-ref", "HEAD", new_head, head)
        if update.returncode != 0:
            return "", "the repository HEAD moved while promoting; the files were copied but not committed"
        # Keep the real index consistent for the promoted paths without
        # disturbing anything else the user had staged.
        if run_git(repo, "reset", "-q", "HEAD", "--", *files).returncode != 0:
            return "", "the files were committed but the index could not be refreshed"
        short = run_git(repo, "rev-parse", "--short", "HEAD")
        return short.stdout.strip(), ""
    finally:
        shutil.rmtree(index_dir, ignore_errors=True)


def promote_install_files(repo_root, source_root, files, card_id="", title=""):
    """Copy an accepted idea's files into the Mixtap3 checkout and commit them.

    Returns (short_hash, "") on success or ("", error). Preflight runs before
    any file is touched; a file or git failure leaves no commit."""
    repo = os.path.realpath(os.path.expanduser(repo_root or ""))
    source = os.path.realpath(os.path.expanduser(source_root or ""))
    files = list(dict.fromkeys(files or []))
    if not files:
        return "", "No installation files to promote"
    if not os.path.isfile(os.path.join(repo, "config", "quickshell", "components.tsv")):
        return "", "not a Mixtap3 git checkout"
    top = run_git(repo, "rev-parse", "--show-toplevel")
    if top.returncode != 0 or os.path.realpath(top.stdout.strip() or os.sep) != repo:
        return "", "not a Mixtap3 git checkout"
    gitdir_proc = run_git(repo, "rev-parse", "--git-dir")
    if gitdir_proc.returncode != 0:
        return "", "not a Mixtap3 git checkout"
    gitdir = gitdir_proc.stdout.strip()
    if not os.path.isabs(gitdir):
        gitdir = os.path.join(repo, gitdir)
    gitdir = os.path.realpath(gitdir)
    # Preflight (no changes): manifest coverage for deployed paths.
    effective = manifest_paths(repo)
    if "config/quickshell/components.tsv" in files:
        effective |= manifest_paths(source)
    actions = []
    for rel in files:
        if not install_path_allowed(rel):
            return "", f"invalid path: {rel}"
        if rel.startswith(("config/", "home/")) and not manifest_covers(rel, effective):
            return "", f"{rel} is not covered by config/quickshell/components.tsv"
        src = os.path.join(source, *rel.split("/"))
        dst = os.path.join(repo, *rel.split("/"))
        if os.path.lexists(src):
            if not stat.S_ISREG(os.lstat(src).st_mode):
                return "", f"not a regular file: {rel}"
            real_src = os.path.realpath(src)
            if not (real_src == source or real_src.startswith(source + os.sep)):
                return "", f"{rel} is outside the source directory"
            mode = "inplace" if real_src == os.path.realpath(dst) else "copy"
            actions.append((mode, rel, src, dst))
        elif run_git(repo, "ls-files", "--error-unmatch", "--", rel).returncode == 0:
            actions.append(("delete", rel, src, dst))
        elif os.path.lexists(dst):
            actions.append(("delete", rel, src, dst))
        else:
            return "", f"missing file: {rel}"
    # Execute under the repository's promotion lock.
    lock_fd = os.open(os.path.join(gitdir, "mixtap3-ideas-promote.lock"), os.O_RDWR | os.O_CREAT, 0o600)
    backup_root = tempfile.mkdtemp(prefix="mixtap3-ideas-backup-")
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        applied = []
        try:
            for mode, rel, src, dst in actions:
                if mode == "inplace":
                    continue  # the agent already edited the checkout itself
                had_backup = _backup_file(dst, rel, backup_root)
                if mode == "copy":
                    _atomic_copy(src, dst)
                elif os.path.lexists(dst):
                    os.unlink(dst)
                applied.append((rel, dst, had_backup))
        except BaseException as exc:
            for rel, dst, had_backup in reversed(applied):
                with contextlib.suppress(OSError):
                    if had_backup:
                        _restore_backup(dst, rel, backup_root)
                    elif os.path.lexists(dst):
                        os.unlink(dst)
            return "", f"{exc.__class__.__name__}: {exc}"
        return _commit_promotion(repo, gitdir, files, card_id, title)
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)
        shutil.rmtree(backup_root, ignore_errors=True)


def record_install_result(snapshot, commit, error):
    """Store a promotion result on the card, unless a newer run took over."""
    with locked_board() as data:
        try:
            card = find_card(data, snapshot["card_id"])
        except IdeasError:
            return
        if card.get("install_token") != snapshot["token"]:
            return
        card["install_commit"] = "" if error else commit
        card["install_error"] = error or ""
        card["install_status"] = "error" if error else "saved"
        card["install_token"] = None
        card["updated"] = now()


# ------------------------------------------------------------------- cli

class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        print(json.dumps({"ok": False, "error": message}))
        sys.exit(2)


def build_parser():
    parser = JsonParser(description="Mixtap3 Ideas board backend")
    sub = parser.add_subparsers(dest="cmd", required=True, parser_class=JsonParser)

    sub.add_parser("list").set_defaults(func=cmd_list)
    sub.add_parser("agents").set_defaults(func=cmd_agents)

    p = sub.add_parser("add")
    p.add_argument("title")
    p.add_argument("--notes", default="")
    p.add_argument("--workdir", default="")
    p.add_argument("--agent", default="")
    p.add_argument("--language", choices=list(LANGUAGES))
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("edit")
    p.add_argument("id")
    p.add_argument("--title")
    p.add_argument("--notes")
    p.add_argument("--workdir")
    p.add_argument("--agent")
    p.add_argument("--language", choices=list(LANGUAGES))
    p.set_defaults(func=cmd_edit)

    p = sub.add_parser("delete")
    p.add_argument("id")
    p.set_defaults(func=cmd_delete)

    p = sub.add_parser("move")
    p.add_argument("id")
    p.add_argument("status")
    p.set_defaults(func=cmd_move)

    p = sub.add_parser("save-install")
    p.add_argument("id")
    p.add_argument("state", choices=["on", "off"])
    p.set_defaults(func=cmd_save_install)

    p = sub.add_parser("plan")
    p.add_argument("id")
    p.add_argument("--agent", default="")
    p.add_argument("--feedback", default="")
    p.add_argument("--language", choices=list(LANGUAGES))
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("implement")
    p.add_argument("id")
    p.add_argument("--agent", default="")
    p.add_argument("--language", choices=list(LANGUAGES))
    p.set_defaults(func=cmd_implement)

    p = sub.add_parser("cancel")
    p.add_argument("id")
    p.set_defaults(func=cmd_cancel)

    p = sub.add_parser("log")
    p.add_argument("id")
    p.add_argument("--phase", choices=sorted(PHASES))
    p.set_defaults(func=cmd_log)

    p = sub.add_parser("_worker")
    p.add_argument("id")
    p.add_argument("command", choices=sorted(PHASES))
    p.add_argument("run_id")
    p.set_defaults(func=cmd_worker)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        result = args.func(args)
    except IdeasError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1
    except OSError as exc:
        print(json.dumps({"ok": False, "error": f"{exc.__class__.__name__}: {exc}"}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
