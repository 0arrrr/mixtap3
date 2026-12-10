import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "config" / "quickshell" / "Modules" / "Ideas" / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))
sys.dont_write_bytecode = True

import mixtap3_ideas as ideas  # noqa: E402

REAL_WHICH = ideas.shutil.which


class IdeasTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.work = self.dir / "work"
        self.work.mkdir()
        env = mock.patch.dict(os.environ, {"MIXTAP3_IDEAS_DIR": str(self.dir / "ideas")})
        env.start()
        self.addCleanup(env.stop)
        # Never spawn a real worker unless a test asks for it.
        patch = mock.patch.object(ideas, "start_worker")
        self.start_worker = patch.start()
        self.addCleanup(patch.stop)
        which = mock.patch.object(ideas.shutil, "which", lambda b: f"/bin/{b}" if b in ("claude", "opencode") else None)
        which.start()
        self.addCleanup(which.stop)

    def run_cmd(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            try:
                code = ideas.main(list(argv))
            except SystemExit as exc:
                code = exc.code
        return code, json.loads(out.getvalue())

    def add(self, title="Idea", **kw):
        argv = ["add", title, "--workdir", str(self.work)]
        for key, value in kw.items():
            argv += [f"--{key}", value]
        code, data = self.run_cmd(*argv)
        self.assertEqual(code, 0, data)
        return data["card"]

    def card(self, card_id):
        return self.run_cmd("list")[1]["cards"][[c["id"] for c in self.run_cmd("list")[1]["cards"]].index(card_id)]

    def set_card(self, card_id, **fields):
        with ideas.locked_board() as data:
            ideas.find_card(data, card_id).update(fields)


class CrudTests(IdeasTestCase):
    def test_add_list_edit_delete(self):
        card = self.add("First", notes="n")
        self.assertEqual(card["status"], "todo")
        self.assertEqual(card["outcome"], "")
        self.assertEqual(card["workdir"], str(self.work))
        self.assertEqual(card["agent"], "claude")
        code, data = self.run_cmd("edit", card["id"], "--title", "Renamed", "--agent", "opencode")
        self.assertEqual((code, data["card"]["title"], data["card"]["agent"]), (0, "Renamed", "opencode"))
        self.assertEqual(len(self.run_cmd("list")[1]["cards"]), 1)
        self.assertEqual(self.run_cmd("delete", card["id"])[0], 0)
        self.assertEqual(self.run_cmd("list")[1]["cards"], [])

    def test_validation_errors_are_json(self):
        code, data = self.run_cmd("add", "  ")
        self.assertEqual((code, data["ok"]), (1, False))
        code, data = self.run_cmd("add", "x", "--workdir", str(self.dir / "missing"))
        self.assertEqual(code, 1)
        self.assertIn("does not exist", data["error"])
        code, data = self.run_cmd("add", "x", "--agent", "nope")
        self.assertIn("Unknown agent", data["error"])
        code, data = self.run_cmd("edit", "nope", "--title", "x")
        self.assertEqual((code, data["ok"]), (1, False))

    def test_relative_workdir_is_rejected(self):
        code, data = self.run_cmd("add", "x", "--workdir", "relative/dir")
        self.assertEqual(code, 1)
        self.assertIn("absolute", data["error"])

    def test_backup_and_malformed_fallback(self):
        self.add("one")
        self.add("two")
        base = Path(ideas.ideas_dir())
        self.assertEqual(stat.S_IMODE(os.stat(base / "board.json.bak").st_mode), 0o600)
        (base / "board.json").write_text("{not json", encoding="utf-8")
        cards = self.run_cmd("list")[1]["cards"]
        self.assertEqual([c["title"] for c in cards], ["one"])  # the .bak holds the previous version

    def test_pid_reuse_is_detected(self):
        start = ideas.proc_start(os.getpid())
        self.assertIsNotNone(start)
        self.assertTrue(ideas.pid_alive(os.getpid(), start))
        self.assertFalse(ideas.pid_alive(os.getpid(), start + 1))
        card = self.add()
        self.set_card(card["id"], running="planning", pid=os.getpid(), pid_start=start + 1)
        self.assertIsNone(self.run_cmd("list")[1]["cards"][0]["running"])

    def test_kill_group_ignores_a_reused_pid(self):
        with mock.patch.object(ideas.os, "killpg") as killpg:
            ideas.kill_group(os.getpid(), (ideas.proc_start(os.getpid()) or 0) + 1)
        killpg.assert_not_called()

    def test_kill_group_escalates_to_sigkill(self):
        with mock.patch.object(ideas.os, "killpg") as killpg, \
                mock.patch.object(ideas, "pid_alive", return_value=True), \
                mock.patch.object(ideas, "KILL_WAIT", 0.1):
            ideas.kill_group(4242)
        self.assertEqual([c.args[1] for c in killpg.call_args_list], [ideas.signal.SIGTERM, ideas.signal.SIGKILL])

    def test_bad_arguments_are_json(self):
        code, data = self.run_cmd("bogus")
        self.assertEqual((code, data["ok"]), (2, False))

    def test_files_are_private(self):
        self.add()
        base = self.dir / "ideas"
        self.assertEqual(stat.S_IMODE(os.stat(base).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(base / "board.json").st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(base / "logs").st_mode), 0o700)


class MoveTests(IdeasTestCase):
    def test_moves_and_history(self):
        card = self.add()
        code, data = self.run_cmd("move", card["id"], "rejected")
        self.assertEqual((code, data["card"]["status"]), (0, "rejected"))
        self.assertEqual(data["card"]["history"][-1]["to"], "rejected")
        self.assertEqual(self.run_cmd("move", card["id"], "todo")[0], 0)

    def test_invalid_moves(self):
        card = self.add()
        self.assertIn("Unknown status", self.run_cmd("move", card["id"], "nope")[1]["error"])
        self.assertIn("already", self.run_cmd("move", card["id"], "todo")[1]["error"])
        self.assertIn("no plan", self.run_cmd("move", card["id"], "accepted")[1]["error"])
        self.set_card(card["id"], plan="p", running="planning", pid=1)
        self.assertIn("running", self.run_cmd("move", card["id"], "rejected")[1]["error"])


class AgentTests(IdeasTestCase):
    def test_detection_uses_which(self):
        code, data = self.run_cmd("agents")
        self.assertEqual([a["id"] for a in data["agents"]], ["claude", "opencode"])

    def test_commands_are_argument_arrays(self):
        prompt = "do it; rm -rf / $(x)"
        expected = {
            ("claude", "plan"): ["claude", "-p", prompt, "--output-format", "json", "--permission-mode", "plan"],
            ("claude", "implement"): [
                "claude", "-p", prompt, "--output-format", "json", "--permission-mode", "acceptEdits",
            ],
            ("opencode", "plan"): ["opencode", "run", "--agent", "plan", prompt],
            ("opencode", "implement"): ["opencode", "run", "--agent", "build", prompt],
            ("codex", "plan"): [
                "codex", "exec", "--sandbox", "read-only", "--skip-git-repo-check",
                "--output-last-message", "/o/file", prompt,
            ],
            ("codex", "implement"): [
                "codex", "exec", "--sandbox", "workspace-write", "--skip-git-repo-check",
                "--output-last-message", "/o/file", prompt,
            ],
            ("gemini", "plan"): ["gemini", "-p", prompt],
            ("gemini", "implement"): ["gemini", "-p", prompt, "--approval-mode", "auto_edit"],
        }
        for (agent, command), argv in expected.items():
            self.assertEqual(ideas.build_command(agent, command, prompt, "/o/file"), argv)
        with self.assertRaises(ideas.IdeasError):
            ideas.build_command("nope", "plan", "x")

    def test_extra_args_are_split_into_an_array(self):
        with mock.patch.dict(os.environ, {"MIXTAP3_IDEAS_CLAUDE_ARGS": "--allowedTools 'Bash(git *)' --x"}):
            argv = ideas.build_command("claude", "implement", "p")
        self.assertEqual(argv[-3:], ["--allowedTools", "Bash(git *)", "--x"])
        with mock.patch.dict(os.environ, {"MIXTAP3_IDEAS_CLAUDE_ARGS": "'unbalanced"}):
            with self.assertRaises(ideas.IdeasError):
                ideas.build_command("claude", "plan", "p")

    def test_plan_prompts_forbid_exit_plan_mode(self):
        self.assertIn("Do not call ExitPlanMode", ideas.PLAN_PROMPT)
        self.assertIn("Do not call ExitPlanMode", ideas.PLAN_FEEDBACK_PROMPT)
        self.assertIn("INSTALL_EVALUATION", ideas.PLAN_PROMPT)
        self.assertIn("INSTALL_EVALUATION", ideas.PLAN_FEEDBACK_PROMPT)

    def test_language_option(self):
        card = self.add(language="en")
        self.assertEqual(card["language"], "en")
        code, data = self.run_cmd("edit", card["id"], "--language", "es")
        self.assertEqual((code, data["card"]["language"]), (0, "es"))
        code, data = self.run_cmd("plan", card["id"], "--language", "en")
        self.assertEqual((code, data["card"]["language"]), (0, "en"))
        for argv in (("add", "T", "--language", "xx"), ("edit", card["id"], "--language", "xx")):
            code, data = self.run_cmd(*argv)
            self.assertEqual((code, data["ok"]), (2, False))

    def test_plan_without_installed_agent(self):
        card = self.add()
        code, data = self.run_cmd("plan", card["id"], "--agent", "codex")
        self.assertEqual(code, 1)
        self.assertIn("not installed", data["error"])


class RunTests(IdeasTestCase):
    def test_plan_starts_worker_and_blocks_double_start(self):
        card = self.add()
        code, data = self.run_cmd("plan", card["id"], "--feedback", "shorter")
        self.assertEqual((code, data["card"]["running"]), (0, "planning"))
        self.start_worker.assert_called_once()
        self.assertEqual(self.start_worker.call_args.args[:2], (card["id"], "plan"))
        self.assertEqual(self.start_worker.call_args.args[2], data["card"]["run_id"])
        self.assertIn("already running", self.run_cmd("plan", card["id"])[1]["error"])
        self.assertIn("running", self.run_cmd("edit", card["id"], "--title", "x")[1]["error"])

    def test_implement_needs_accepted_plan(self):
        card = self.add()
        self.assertIn("Cannot implement", self.run_cmd("implement", card["id"])[1]["error"])
        self.set_card(card["id"], status="accepted", plan="step 1")
        code, data = self.run_cmd("implement", card["id"])
        self.assertEqual((code, data["card"]["running"]), (0, "implementing"))

    def test_starting_a_run_clears_the_previous_outcome(self):
        card = self.add()
        self.set_card(card["id"], status="accepted", plan="step 1", outcome="ok")
        code, data = self.run_cmd("implement", card["id"])
        self.assertEqual((code, data["card"]["outcome"]), (0, ""))

    def test_cancel_kills_group(self):
        card = self.add()
        self.set_card(card["id"], running="planning", pid=4242)
        with mock.patch.object(ideas.os, "killpg") as killpg:
            code, data = self.run_cmd("cancel", card["id"])
        killpg.assert_called_once_with(4242, ideas.signal.SIGTERM)  # not alive: no SIGKILL
        self.assertEqual((code, data["card"]["running"], data["card"]["error"]), (0, None, "Cancelled"))
        self.assertIn("not running", self.run_cmd("cancel", card["id"])[1]["error"])

    def test_stale_pid_is_cleared_by_list(self):
        card = self.add()
        self.set_card(card["id"], running="planning", pid=999999999)
        cards = self.run_cmd("list")[1]["cards"]
        self.assertIsNone(cards[0]["running"])
        self.assertTrue(cards[0]["error"])

    def test_live_pid_is_kept(self):
        card = self.add()
        self.set_card(card["id"], running="planning", pid=os.getpid())
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["running"], "planning")

    def test_starting_without_pid_goes_stale_after_grace(self):
        card = self.add()
        self.set_card(card["id"], running="planning", pid=None, started=ideas.now())
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["running"], "planning")
        self.set_card(card["id"], started=ideas.now() - ideas.STARTING_GRACE - 5)
        self.assertIsNone(self.run_cmd("list")[1]["cards"][0]["running"])

    def test_log_command(self):
        card = self.add()
        self.run_cmd("plan", card["id"])
        Path(ideas.log_path(card["id"], "plan")).write_text("hello", encoding="utf-8")
        code, data = self.run_cmd("log", card["id"])
        self.assertEqual((code, data["log"], data["phase"]), (0, "hello", "plan"))
        self.assertEqual(stat.S_IMODE(os.stat(ideas.log_path(card["id"], "plan")).st_mode), 0o600)


class WorkerTests(IdeasTestCase):
    """Run the real worker against a fake `claude` script found on PATH."""

    def fake_agent(self, body):
        bindir = self.dir / "bin"
        bindir.mkdir(exist_ok=True)
        script = bindir / "claude"
        script.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        script.chmod(0o755)
        patch = mock.patch.dict(os.environ, {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)
        # Use the real which again so the PATH script is found.
        ideas.shutil.which = REAL_WHICH

    def setUp(self):
        super().setUp()
        self._which = ideas.shutil.which

    def tearDown(self):
        ideas.shutil.which = REAL_WHICH

    def rid(self, card_id):
        with ideas.locked_board() as data:
            return ideas.find_card(data, card_id)["run_id"]

    def started(self, card_id, command):
        code, data = self.run_cmd(command, card_id)
        self.assertEqual(code, 0, data)

    def test_plan_success_moves_to_plan(self):
        self.fake_agent('echo "PLAN for $2"; pwd')
        card = self.add("Cool", notes="notes")
        self.started(card["id"], "plan")
        self.assertEqual(ideas.run_worker(card["id"], "plan", self.rid(card["id"])), 0)
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual((got["status"], got["running"], got["error"]), ("plan", None, ""))
        self.assertEqual(got["outcome"], "")
        self.assertIn("PLAN for Idea: Cool", got["plan"])
        self.assertIn(str(self.work), got["plan"])  # ran in the chosen directory

    def test_implement_success_moves_to_done(self):
        self.fake_agent('echo "changed things"; echo "$@" > "$PWD/args.txt"')
        card = self.add()
        self.set_card(card["id"], status="accepted", plan="the plan")
        self.started(card["id"], "implement")
        self.assertEqual(ideas.run_worker(card["id"], "implement", self.rid(card["id"])), 0)
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual((got["status"], got["result"]), ("done", "changed things"))
        self.assertEqual(got["outcome"], "ok")
        args = (self.work / "args.txt").read_text(encoding="utf-8")
        self.assertIn("acceptEdits", args)
        self.assertIn("the plan", args)

    def test_implement_failure_keeps_accepted_with_error_outcome(self):
        self.fake_agent('echo "boom" >&2; exit 4')
        card = self.add()
        self.set_card(card["id"], status="accepted", plan="the plan")
        self.started(card["id"], "implement")
        self.assertEqual(ideas.run_worker(card["id"], "implement", self.rid(card["id"])), 1)
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual((got["status"], got["outcome"]), ("accepted", "error"))
        self.assertIn("status 4", got["error"])

    def test_failure_keeps_status_and_sets_error(self):
        self.fake_agent('echo "boom" >&2; exit 3')
        card = self.add()
        self.started(card["id"], "plan")
        self.assertEqual(ideas.run_worker(card["id"], "plan", self.rid(card["id"])), 1)
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual((got["status"], got["running"]), ("todo", None))
        self.assertEqual(got["outcome"], "")
        self.assertIn("status 3", got["error"])
        self.assertIn("boom", got["error"])

    def test_cancel_implement_sets_error_outcome(self):
        card = self.add()
        self.set_card(card["id"], status="accepted", plan="the plan")
        self.started(card["id"], "implement")
        with mock.patch.object(ideas.os, "killpg"):
            code, data = self.run_cmd("cancel", card["id"])
        self.assertEqual((code, data["card"]["outcome"]), (0, "error"))

    def test_stale_implement_sets_error_outcome(self):
        card = self.add()
        self.set_card(card["id"], running="implementing", last_phase="implement", pid=999999999)
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertIsNone(got["running"])
        self.assertEqual(got["outcome"], "error")

    def test_cancelled_run_is_not_overwritten(self):
        self.fake_agent('echo late')
        card = self.add()
        self.started(card["id"], "plan")
        old = self.rid(card["id"])
        ideas.finish(card["id"], "plan", "other", True, "stale", "")  # wrong run id: ignored
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["plan"], "")
        self.run_cmd("cancel", card["id"])
        self.assertEqual(ideas.run_worker(card["id"], "plan", old), 1)
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["status"], "todo")

    def test_replan_prompt_includes_feedback(self):
        self.fake_agent('echo "$2"')
        card = self.add()
        self.set_card(card["id"], status="rejected", plan="old plan")
        code, _ = self.run_cmd("plan", card["id"], "--feedback", "use sqlite")
        self.assertEqual(code, 0)
        ideas.run_worker(card["id"], "plan", self.rid(card["id"]))
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual(got["status"], "plan")
        self.assertIn("use sqlite", got["plan"])
        self.assertIn("old plan", got["plan"])


    def test_prompt_language_defaults_to_spanish(self):
        self.fake_agent('echo "$2"')
        card = self.add()
        self.started(card["id"], "plan")
        ideas.run_worker(card["id"], "plan", self.rid(card["id"]))
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual(got["language"], "es")
        self.assertIn("Write your entire answer in Spanish", got["plan"])
        self.assertIn("GitHub-flavored Markdown", got["plan"])
        self.assertIn("Do not call ExitPlanMode", got["plan"])

    def test_prompt_language_english_for_plan_and_implement(self):
        self.fake_agent('echo "$2"')
        card = self.add(language="en")
        self.started(card["id"], "plan")
        ideas.run_worker(card["id"], "plan", self.rid(card["id"]))
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertIn("answer in English", got["plan"])
        self.run_cmd("move", card["id"], "accepted")
        self.started(card["id"], "implement")
        ideas.run_worker(card["id"], "implement", self.rid(card["id"]))
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertIn("answer in English", got["result"])

    def test_card_without_language_or_unknown_falls_back_to_spanish(self):
        self.fake_agent('echo "$2"')
        card = self.add()
        self.set_card(card["id"], language="xx")
        self.started(card["id"], "plan")
        ideas.run_worker(card["id"], "plan", self.rid(card["id"]))
        self.assertIn("answer in Spanish", self.run_cmd("list")[1]["cards"][0]["plan"])

    def test_plan_cancel_plan_runs_only_the_newest_worker(self):
        self.fake_agent('echo "ran $RUN"')
        card = self.add()
        self.started(card["id"], "plan")
        first = self.rid(card["id"])
        self.run_cmd("cancel", card["id"])
        self.started(card["id"], "plan")
        second = self.rid(card["id"])
        self.assertNotEqual(first, second)
        self.assertEqual(ideas.run_worker(card["id"], "plan", first), 1)  # stale worker exits
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["running"], "planning")
        self.assertEqual(ideas.run_worker(card["id"], "plan", second), 0)
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["status"], "plan")

    def test_stderr_stays_out_of_the_plan(self):
        self.fake_agent('echo "warning" >&2; echo "the plan"')
        card = self.add()
        self.started(card["id"], "plan")
        ideas.run_worker(card["id"], "plan", self.rid(card["id"]))
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual(got["plan"], "the plan")
        log = self.run_cmd("log", card["id"])[1]
        self.assertEqual((log["log"].strip(), log["err"].strip()), ("the plan", "warning"))
        err = ideas.err_path(card["id"], "plan")
        self.assertEqual(stat.S_IMODE(os.stat(err).st_mode), 0o600)

    def test_claude_json_result_is_stored_and_ansi_stripped(self):
        # The doubled backslashes survive printf so the JSON keeps a \u001b
        # escape; a real ESC byte would make the document invalid JSON on
        # shells whose printf understands \u (bash as /bin/sh).
        self.fake_agent("""printf '{"type":"result","is_error":false,"result":"\\\\u001b[1mPLAN\\\\u001b[0m text"}'""")
        card = self.add()
        self.started(card["id"], "plan")
        ideas.run_worker(card["id"], "plan", self.rid(card["id"]))
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["plan"], "PLAN text")

    def test_claude_json_error_is_a_failure(self):
        self.fake_agent("""printf '{"is_error":true,"result":"rate limited"}'""")
        card = self.add()
        self.started(card["id"], "plan")
        ideas.run_worker(card["id"], "plan", self.rid(card["id"]))
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual(got["status"], "todo")
        self.assertIn("rate limited", got["error"])

    def test_codex_output_file_is_stored(self):
        bindir = self.dir / "bin"
        bindir.mkdir(exist_ok=True)
        script = bindir / "codex"
        script.write_text(
            '#!/bin/sh\nwhile [ $# -gt 0 ]; do [ "$1" = --output-last-message ] && out="$2"; shift; done\n'
            'echo noise; echo "codex plan" > "$out"\n',
            encoding="utf-8",
        )
        script.chmod(0o755)
        patch = mock.patch.dict(os.environ, {"PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}"})
        patch.start()
        self.addCleanup(patch.stop)
        ideas.shutil.which = REAL_WHICH
        card = self.add(agent="codex")
        self.started(card["id"], "plan")
        ideas.run_worker(card["id"], "plan", self.rid(card["id"]))
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["plan"], "codex plan")

    def test_card_without_workdir_uses_a_private_scratch_dir(self):
        self.fake_agent("pwd")
        code, data = self.run_cmd("add", "scratch")
        self.assertEqual(data["card"]["workdir"], "")
        cid = data["card"]["id"]
        self.started(cid, "plan")
        ideas.run_worker(cid, "plan", self.rid(cid))
        expected = Path(ideas.ideas_dir()) / "work" / cid
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["plan"], str(expected))
        self.assertEqual(stat.S_IMODE(os.stat(expected).st_mode), 0o700)


class InstallParseTests(unittest.TestCase):
    """The install trailer is optional plain text; a bad one never blocks."""

    def build(self, evaluation, reason="because", files="packages.txt"):
        return (
            "The plan body.\n\n"
            f"INSTALL_EVALUATION: {evaluation}\n"
            f"INSTALL_REASON: {reason}\n"
            f"INSTALL_FILES: {files}"
        )

    def test_installable_plan_is_split_and_normalised(self):
        clean, evaluation, reason, files = ideas.parse_install_trailer(
            self.build(
                "installable",
                "needs install",
                " packages.txt , config/quickshell/x.qml,,packages.txt ",
            )
        )
        self.assertEqual(clean, "The plan body.")
        self.assertEqual(evaluation, "installable")
        self.assertEqual(reason, "needs install")
        self.assertEqual(files, ["packages.txt", "config/quickshell/x.qml"])

    def test_no_trailer_keeps_the_plan_intact(self):
        text = "just a plan\nwith lines"
        self.assertEqual(ideas.parse_install_trailer(text), (text, "", "", []))

    def test_trailer_not_at_the_end_is_ignored(self):
        text = self.build("installable") + "\n\nExtra prose after."
        self.assertEqual(ideas.parse_install_trailer(text), (text, "", "", []))

    def test_not_installable_drops_files(self):
        clean, evaluation, reason, files = ideas.parse_install_trailer(
            self.build("not-installable", "no", "config/quickshell/x.qml")
        )
        self.assertEqual((clean, evaluation, files), ("The plan body.", "not-installable", []))
        self.assertEqual(reason, "no")

    def test_invalid_cases_degrade_but_keep_the_plan(self):
        cases = [
            self.build("maybe"),  # unknown evaluation
            self.build("installable", files=""),  # no files
            self.build("installable", files=","),  # only separators
            self.build("installable", files="docs/x.md"),  # rejected path
        ]
        for text in cases:
            clean, evaluation, reason, files = ideas.parse_install_trailer(text)
            self.assertEqual(clean, "The plan body.")
            self.assertEqual((evaluation, files), ("not-installable", []))
            self.assertTrue(reason)

    def test_too_many_files_degrade(self):
        files = ",".join(f"config/x{i}" for i in range(51))
        _, evaluation, reason, files = ideas.parse_install_trailer(self.build("installable", files=files))
        self.assertEqual((evaluation, files), ("not-installable", []))
        self.assertIn("too many files", reason)

    def test_rejected_paths(self):
        for rel in (
            "docs/x.md",
            "../fuera",
            "/abs",
            "config/../secret",
            "a//b",
            ".claude/settings.json",
            "assets/x.png",
            "trailing dir/",
            "config/x/",
            "back\\slash",
            "~/x",
        ):
            self.assertFalse(ideas.install_path_allowed(rel), rel)

    def test_accepted_paths(self):
        for rel in (
            "etc/sddm.conf",
            "ai/instructions.md",
            ".claude/agents/mixtap3-x.md",
            ".claude/skills/mixtap3-y/SKILL.md",
            "os/cachyos-install.sh",
            "Cargo.lock",
            "Cargo.toml",
            "config/quickshell/Core/Constants.qml",
            "home/.zshrc",
            "lib/foo.sh",
            "cli/src/main.rs",
            "packages.txt",
            "packages-aur.txt",
            "bootstrap.sh",
            "install.sh",
            "update.sh",
        ):
            self.assertTrue(ideas.install_path_allowed(rel), rel)

    def test_reason_is_truncated_to_200_chars(self):
        _, _, reason, _ = ideas.parse_install_trailer(self.build("installable", reason="x" * 500))
        self.assertEqual(len(reason), 200)
        _, _, reason, _ = ideas.parse_install_trailer(
            self.build("installable", reason="y" * 500, files="docs/x.md")
        )
        self.assertEqual(len(reason), 200)


class InstallLifecycleTests(IdeasTestCase):
    def rid(self, card_id):
        with ideas.locked_board() as data:
            return ideas.find_card(data, card_id)["run_id"]

    def install_fields(self, card):
        return {key: card.get(key) for key in ideas.INSTALL_DEFAULTS}

    def configured(self, **overrides):
        card = self.add()
        fields = {
            "install_eval": "installable",
            "install_reason": "ok",
            "install_files": ["packages.txt"],
            "save_for_install": True,
            "install_status": "saved",
            "install_commit": "abc1234",
            "install_error": "",
            "install_token": None,
        }
        fields.update(overrides)
        self.set_card(card["id"], **fields)
        return card

    def test_add_has_install_defaults(self):
        self.assertEqual(self.install_fields(self.add()), ideas.INSTALL_DEFAULTS)

    def test_save_install_requires_an_installable_plan(self):
        card = self.add()
        self.assertEqual(self.run_cmd("save-install", card["id"], "on")[0], 1)
        self.set_card(card["id"], install_eval="not-installable")
        self.assertEqual(self.run_cmd("save-install", card["id"], "on")[0], 1)
        self.set_card(card["id"], install_eval="installable", status="done")
        self.assertIn("already done", self.run_cmd("save-install", card["id"], "on")[1]["error"])

    def test_save_install_on_and_off(self):
        card = self.configured(save_for_install=False)
        code, data = self.run_cmd("save-install", card["id"], "on")
        self.assertEqual((code, data["card"]["save_for_install"]), (0, True))
        code, data = self.run_cmd("save-install", card["id"], "off")
        self.assertEqual((code, data["card"]["save_for_install"]), (0, False))
        self.set_card(card["id"], running="planning", pid=4242)
        self.assertIn("running", self.run_cmd("save-install", card["id"], "off")[1]["error"])

    def test_plan_begin_clears_the_evaluation(self):
        card = self.configured()
        code, data = self.run_cmd("plan", card["id"])
        self.assertEqual(code, 0)
        self.assertEqual(self.install_fields(data["card"]), ideas.INSTALL_DEFAULTS)

    def test_plan_finish_stores_the_trailer(self):
        card = self.add()
        self.run_cmd("plan", card["id"])
        self.set_card(card["id"], save_for_install=True)
        ideas.finish(
            card["id"],
            "plan",
            self.rid(card["id"]),
            True,
            "the body\nINSTALL_EVALUATION: installable\nINSTALL_REASON: fine\nINSTALL_FILES: packages.txt",
            "",
        )
        got = self.card(card["id"])
        self.assertEqual(got["plan"], "the body")
        self.assertEqual(
            (got["install_eval"], got["install_reason"], got["install_files"]),
            ("installable", "fine", ["packages.txt"]),
        )
        self.assertFalse(got["save_for_install"])

    def test_implement_begin_keeps_the_evaluation_and_clears_results(self):
        card = self.configured()
        self.set_card(card["id"], status="accepted", plan="plan")
        code, data = self.run_cmd("implement", card["id"])
        self.assertEqual(code, 0)
        self.assertEqual(
            (data["card"]["install_eval"], data["card"]["install_files"], data["card"]["save_for_install"]),
            ("installable", ["packages.txt"], True),
        )
        self.assertEqual(
            (
                data["card"]["install_status"],
                data["card"]["install_commit"],
                data["card"]["install_error"],
                data["card"]["install_token"],
            ),
            ("", "", "", None),
        )

    def test_move_to_todo_clears_and_other_moves_keep(self):
        card = self.configured()
        self.set_card(card["id"], status="accepted", plan="plan")
        self.run_cmd("move", card["id"], "done")
        self.assertEqual(self.card(card["id"])["install_eval"], "installable")
        self.run_cmd("move", card["id"], "todo")
        self.assertEqual(self.install_fields(self.card(card["id"])), ideas.INSTALL_DEFAULTS)

    def test_edit_workdir_change_clears_but_title_does_not(self):
        card = self.configured()
        code, data = self.run_cmd("edit", card["id"], "--title", "Renamed")
        self.assertEqual((code, data["card"]["install_eval"]), (0, "installable"))
        other = self.dir / "other"
        other.mkdir()
        code, data = self.run_cmd("edit", card["id"], "--workdir", str(other))
        self.assertEqual((code, data["card"]["install_eval"]), (0, ""))
        self.assertEqual(data["card"]["install_files"], [])

    def test_edit_same_normalized_workdir_keeps_the_evaluation(self):
        card = self.configured()
        code, data = self.run_cmd("edit", card["id"], "--workdir", str(self.work) + "/")
        self.assertEqual((code, data["card"]["install_eval"]), (0, "installable"))


class PromoteTests(WorkerTests):
    """Promotion copies into a throwaway git checkout, never ~/.mixtap3."""

    def setUp(self):
        super().setUp()
        self.repo = self.dir / "repo"
        self.repo.mkdir()
        manifest = self.repo / "config" / "quickshell" / "components.tsv"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            "# manifest\n"
            "id\tlabel\tcategory\tcore\tpaths\tpackages\ttheme\tfont\treload\tdescription\n"
            "quickshell\tQ\tcore\t1\tconfig/quickshell\t\t\t\t\t\n"
            "zsh\tZ\tterm\t0\tconfig/zsh,home/.zshrc\t\t\t\t\t\n",
            encoding="utf-8",
        )
        (self.repo / "packages.txt").write_text("bash\n", encoding="utf-8")
        (self.repo / "config" / "quickshell" / "old.conf").write_text("old\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.git("add", "-A")
        self.git("commit", "-qm", "init")
        env = mock.patch.dict(os.environ, {"MIXTAP3_IDEAS_REPO": str(self.repo)})
        env.start()
        self.addCleanup(env.stop)

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=str(self.repo), capture_output=True, text=True, check=True
        )

    def head(self):
        return self.git("rev-parse", "HEAD").stdout.strip()

    def short(self):
        return self.git("rev-parse", "--short", "HEAD").stdout.strip()

    def changed_files(self):
        out = self.git("show", "--pretty=format:", "--name-only", "HEAD").stdout
        return [line for line in out.splitlines() if line.strip()]

    def installable(self, files, workdir=None, save=True):
        if workdir is None:
            code, data = self.run_cmd("add", "Promote me")
        else:
            code, data = self.run_cmd("add", "Promote me", "--workdir", str(workdir))
        self.assertEqual(code, 0, data)
        card_id = data["card"]["id"]
        self.set_card(
            card_id,
            status="accepted",
            plan="the plan",
            install_eval="installable",
            install_reason="fine",
            install_files=files,
            save_for_install=save,
        )
        return card_id

    def implement(self, card_id):
        self.started(card_id, "implement")
        return ideas.run_worker(card_id, "implement", self.rid(card_id))

    def test_scratch_copy_is_committed(self):
        self.fake_agent(
            "mkdir -p config/quickshell\n"
            'echo "new" > config/quickshell/new.conf\n'
            'echo "bash zsh" > packages.txt\n'
            'echo "not listed" > unlisted.txt\n'
            'echo "done"'
        )
        card_id = self.installable(["config/quickshell/new.conf", "packages.txt"])
        before = self.head()
        self.assertEqual(self.implement(card_id), 0)
        got = self.card(card_id)
        self.assertEqual((got["status"], got["install_status"]), ("done", "saved"))
        self.assertEqual(got["install_commit"], self.short())
        self.assertNotEqual(self.head(), before)
        self.assertEqual((self.repo / "config" / "quickshell" / "new.conf").read_text(), "new\n")
        self.assertEqual((self.repo / "packages.txt").read_text(), "bash zsh\n")
        self.assertFalse((self.repo / "unlisted.txt").exists())
        self.assertEqual(sorted(self.changed_files()), ["config/quickshell/new.conf", "packages.txt"])

    def test_in_repo_edit_is_committed_without_copying(self):
        self.fake_agent('echo "changed in place" > packages.txt; echo done')
        card_id = self.installable(["packages.txt"], workdir=self.repo)
        self.assertEqual(self.implement(card_id), 0)
        got = self.card(card_id)
        self.assertEqual((got["install_status"], got["install_commit"]), ("saved", self.short()))
        self.assertEqual((self.repo / "packages.txt").read_text(), "changed in place\n")
        self.assertEqual(self.changed_files(), ["packages.txt"])

    def test_no_opt_in_leaves_the_checkout_alone(self):
        self.fake_agent('echo "x" > packages.txt; echo done')
        card_id = self.installable(["packages.txt"], workdir=self.repo, save=False)
        before = self.head()
        self.assertEqual(self.implement(card_id), 0)
        got = self.card(card_id)
        self.assertEqual((got["install_status"], got["install_commit"]), ("", ""))
        self.assertEqual(self.head(), before)

    def test_missing_promised_file_aborts_the_whole_promotion(self):
        self.fake_agent("echo done")
        card_id = self.installable(["config/quickshell/missing.conf"])
        before = self.head()
        self.assertEqual(self.implement(card_id), 0)
        got = self.card(card_id)
        self.assertEqual((got["status"], got["outcome"]), ("done", "ok"))
        self.assertEqual(got["install_status"], "error")
        self.assertIn("missing", got["install_error"])
        self.assertEqual(self.head(), before)
        self.assertFalse((self.repo / "config" / "quickshell" / "missing.conf").exists())

    def test_scratch_delete_removes_the_tracked_file(self):
        self.fake_agent("echo done")
        card_id = self.installable(["config/quickshell/old.conf"])
        self.assertEqual(self.implement(card_id), 0)
        self.assertEqual(self.card(card_id)["install_status"], "saved")
        self.assertFalse((self.repo / "config" / "quickshell" / "old.conf").exists())
        self.assertEqual(self.changed_files(), ["config/quickshell/old.conf"])

    def test_in_repo_delete_is_committed(self):
        self.fake_agent("rm -f config/quickshell/old.conf; echo done")
        card_id = self.installable(["config/quickshell/old.conf"], workdir=self.repo)
        self.assertEqual(self.implement(card_id), 0)
        self.assertEqual(self.card(card_id)["install_status"], "saved")
        self.assertFalse((self.repo / "config" / "quickshell" / "old.conf").exists())
        self.assertEqual(self.changed_files(), ["config/quickshell/old.conf"])

    def test_new_config_dir_needs_a_manifest_row(self):
        self.fake_agent("mkdir -p config/newdir; echo x > config/newdir/file.conf; echo done")
        card_id = self.installable(["config/newdir/file.conf"])
        before = self.head()
        self.assertEqual(self.implement(card_id), 0)
        got = self.card(card_id)
        self.assertEqual(got["install_status"], "error")
        self.assertIn("components.tsv", got["install_error"])
        self.assertEqual(self.head(), before)
        self.assertFalse((self.repo / "config" / "newdir" / "file.conf").exists())

    def test_manifest_update_in_the_same_plan_covers_a_new_dir(self):
        manifest = (
            "# manifest\n"
            "id\tlabel\tcategory\tcore\tpaths\tpackages\ttheme\tfont\treload\tdescription\n"
            "quickshell\tQ\tcore\t1\tconfig/quickshell\t\t\t\t\t\n"
            "newdir\tN\tcore\t0\tconfig/newdir\t\t\t\t\t\n"
        )
        self.fake_agent(
            "mkdir -p config/newdir config/quickshell\n"
            "cat > config/quickshell/components.tsv <<'EOF'\n"
            + manifest
            + "EOF\n"
            "echo x > config/newdir/file.conf\n"
            "echo done"
        )
        card_id = self.installable(["config/newdir/file.conf", "config/quickshell/components.tsv"])
        self.assertEqual(self.implement(card_id), 0)
        self.assertEqual(self.card(card_id)["install_status"], "saved")
        self.assertEqual((self.repo / "config" / "newdir" / "file.conf").read_text(), "x\n")
        self.assertIn("newdir", (self.repo / "config" / "quickshell" / "components.tsv").read_text())

    def test_implement_failure_never_promotes(self):
        self.fake_agent("echo boom >&2; exit 5")
        card_id = self.installable(["packages.txt"])
        before = self.head()
        self.assertEqual(self.implement(card_id), 1)
        got = self.card(card_id)
        self.assertEqual((got["status"], got["outcome"]), ("accepted", "error"))
        self.assertEqual(got["install_status"], "")
        self.assertTrue(got["save_for_install"])
        self.assertEqual(self.head(), before)

    def test_pre_staged_change_stays_out_of_the_promotion_commit(self):
        unrelated = self.repo / "unrelated.txt"
        unrelated.write_text("one\n", encoding="utf-8")
        self.git("add", "unrelated.txt")
        self.git("commit", "-qm", "add unrelated")
        unrelated.write_text("two\n", encoding="utf-8")
        self.git("add", "unrelated.txt")
        self.fake_agent('echo "promoted" > packages.txt; echo done')
        card_id = self.installable(["packages.txt"], workdir=self.repo)
        self.assertEqual(self.implement(card_id), 0)
        self.assertEqual(self.changed_files(), ["packages.txt"])
        self.assertEqual(self.git("diff", "--cached", "--name-only").stdout.split(), ["unrelated.txt"])
        self.assertEqual(self.git("show", "HEAD:unrelated.txt").stdout, "one\n")

    def test_missing_identity_uses_the_ideas_author(self):
        self.git("config", "--unset", "user.name")
        self.git("config", "--unset", "user.email")
        self.fake_agent('echo "promoted" > packages.txt; echo done')
        card_id = self.installable(["packages.txt"], workdir=self.repo)
        with mock.patch.dict(
            os.environ,
            {"HOME": "", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"},
        ):
            self.assertEqual(self.implement(card_id), 0)
        self.assertEqual(
            self.git("log", "-1", "--pretty=%an <%ae>").stdout.strip(),
            "Mixtap3 Ideas <ideas@mixtap3.invalid>",
        )

    def test_repo_without_git_is_an_error_not_a_crash(self):
        nogit = self.dir / "nogit"
        manifest = nogit / "config" / "quickshell" / "components.tsv"
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            "id\tlabel\tcategory\tcore\tpaths\tpackages\ttheme\tfont\treload\tdescription\n",
            encoding="utf-8",
        )
        self.fake_agent("echo done")
        card_id = self.installable(["packages.txt"])
        with mock.patch.dict(os.environ, {"MIXTAP3_IDEAS_REPO": str(nogit)}):
            self.assertEqual(self.implement(card_id), 0)
        got = self.card(card_id)
        self.assertEqual((got["status"], got["outcome"], got["install_status"]), ("done", "ok", "error"))
        self.assertIn("not a Mixtap3 git checkout", got["install_error"])

    def test_symlink_source_outside_the_working_directory_aborts(self):
        self.fake_agent(
            "mkdir -p config/quickshell; ln -s /etc/passwd config/quickshell/passwd.conf; echo done"
        )
        card_id = self.installable(["config/quickshell/passwd.conf"])
        before = self.head()
        self.assertEqual(self.implement(card_id), 0)
        got = self.card(card_id)
        self.assertEqual(got["install_status"], "error")
        self.assertIn("regular", got["install_error"])
        self.assertEqual(self.head(), before)

    def test_executable_bit_survives(self):
        self.fake_agent(
            'printf "#!/bin/sh\\necho hi\\n" > bootstrap.sh; chmod 755 bootstrap.sh; echo done'
        )
        card_id = self.installable(["bootstrap.sh"])
        self.assertEqual(self.implement(card_id), 0)
        self.assertEqual(self.card(card_id)["install_status"], "saved")
        self.assertEqual(self.git("ls-files", "-s", "bootstrap.sh").stdout.split()[0], "100755")

    def test_finish_with_a_wrong_run_id_does_nothing(self):
        self.fake_agent("echo done")
        card_id = self.installable(["packages.txt"])
        self.started(card_id, "implement")
        before = self.head()
        self.assertIsNone(
            ideas.finish(card_id, "implement", "wrong", True, "output", "", str(self.repo))
        )
        self.assertEqual(self.head(), before)
        got = self.card(card_id)
        self.assertEqual((got["status"], got["install_status"]), ("accepted", ""))


class StartWorkerTests(unittest.TestCase):
    def test_worker_is_detached(self):
        with mock.patch.object(ideas.subprocess, "Popen") as popen:
            ideas.start_worker("abc", "plan", "rid")
        argv = popen.call_args.args[0]
        kwargs = popen.call_args.kwargs
        self.assertEqual(argv[-4:], ["_worker", "abc", "plan", "rid"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertNotIn("shell", kwargs)


if __name__ == "__main__":
    unittest.main()
