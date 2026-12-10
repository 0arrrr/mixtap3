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
            ("claude", "plan"): ["claude", "-p", prompt, "--permission-mode", "plan"],
            ("claude", "implement"): ["claude", "-p", prompt, "--permission-mode", "acceptEdits"],
            ("opencode", "plan"): ["opencode", "run", "--agent", "plan", prompt],
            ("opencode", "implement"): ["opencode", "run", "--agent", "build", prompt],
            ("codex", "plan"): ["codex", "exec", "--sandbox", "read-only", prompt],
            ("codex", "implement"): ["codex", "exec", "--full-auto", prompt],
            ("gemini", "plan"): ["gemini", "-p", prompt],
            ("gemini", "implement"): ["gemini", "-p", prompt, "--approval-mode", "auto_edit"],
        }
        for (agent, command), argv in expected.items():
            self.assertEqual(ideas.build_command(agent, command, prompt), argv)
        with self.assertRaises(ideas.IdeasError):
            ideas.build_command("nope", "plan", "x")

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
        self.start_worker.assert_called_once_with(card["id"], "plan")
        self.assertIn("already running", self.run_cmd("plan", card["id"])[1]["error"])
        self.assertIn("running", self.run_cmd("edit", card["id"], "--title", "x")[1]["error"])

    def test_implement_needs_accepted_plan(self):
        card = self.add()
        self.assertIn("Cannot implement", self.run_cmd("implement", card["id"])[1]["error"])
        self.set_card(card["id"], status="accepted", plan="step 1")
        code, data = self.run_cmd("implement", card["id"])
        self.assertEqual((code, data["card"]["running"]), (0, "implementing"))

    def test_cancel_kills_group(self):
        card = self.add()
        self.set_card(card["id"], running="planning", pid=4242)
        with mock.patch.object(ideas.os, "killpg") as killpg:
            code, data = self.run_cmd("cancel", card["id"])
        killpg.assert_called_once_with(4242, ideas.signal.SIGTERM)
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
        ideas.shutil.which = __import__("shutil").which

    def setUp(self):
        super().setUp()
        self._which = ideas.shutil.which

    def tearDown(self):
        ideas.shutil.which = self._which

    def started(self, card_id, command):
        code, data = self.run_cmd(command, card_id)
        self.assertEqual(code, 0, data)

    def test_plan_success_moves_to_plan(self):
        self.fake_agent('echo "PLAN for $2"; pwd')
        card = self.add("Cool", notes="notes")
        self.started(card["id"], "plan")
        self.assertEqual(ideas.run_worker(card["id"], "plan"), 0)
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual((got["status"], got["running"], got["error"]), ("plan", None, ""))
        self.assertIn("PLAN for Idea: Cool", got["plan"])
        self.assertIn(str(self.work), got["plan"])  # ran in the chosen directory

    def test_implement_success_moves_to_done(self):
        self.fake_agent('echo "changed things"; echo "$@" > "$PWD/args.txt"')
        card = self.add()
        self.set_card(card["id"], status="accepted", plan="the plan")
        self.started(card["id"], "implement")
        self.assertEqual(ideas.run_worker(card["id"], "implement"), 0)
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual((got["status"], got["result"]), ("done", "changed things"))
        args = (self.work / "args.txt").read_text(encoding="utf-8")
        self.assertIn("acceptEdits", args)
        self.assertIn("the plan", args)

    def test_failure_keeps_status_and_sets_error(self):
        self.fake_agent('echo "boom" >&2; exit 3')
        card = self.add()
        self.started(card["id"], "plan")
        self.assertEqual(ideas.run_worker(card["id"], "plan"), 1)
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual((got["status"], got["running"]), ("todo", None))
        self.assertIn("status 3", got["error"])
        self.assertIn("boom", got["error"])

    def test_cancelled_run_is_not_overwritten(self):
        self.fake_agent('echo late')
        card = self.add()
        self.started(card["id"], "plan")
        ideas.finish(card["id"], "plan", 1, True, "stale", "")  # wrong pid: ignored
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["plan"], "")
        self.run_cmd("cancel", card["id"])
        self.assertEqual(ideas.run_worker(card["id"], "plan"), 1)
        self.assertEqual(self.run_cmd("list")[1]["cards"][0]["status"], "todo")

    def test_replan_prompt_includes_feedback(self):
        self.fake_agent('echo "$2"')
        card = self.add()
        self.set_card(card["id"], status="rejected", plan="old plan")
        code, _ = self.run_cmd("plan", card["id"], "--feedback", "use sqlite")
        self.assertEqual(code, 0)
        ideas.run_worker(card["id"], "plan")
        got = self.run_cmd("list")[1]["cards"][0]
        self.assertEqual(got["status"], "plan")
        self.assertIn("use sqlite", got["plan"])
        self.assertIn("old plan", got["plan"])


class StartWorkerTests(unittest.TestCase):
    def test_worker_is_detached(self):
        with mock.patch.object(ideas.subprocess, "Popen") as popen:
            ideas.start_worker("abc", "plan")
        argv = popen.call_args.args[0]
        kwargs = popen.call_args.kwargs
        self.assertEqual(argv[-3:], ["_worker", "abc", "plan"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertNotIn("shell", kwargs)


if __name__ == "__main__":
    unittest.main()
