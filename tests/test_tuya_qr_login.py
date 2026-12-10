import io
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "config" / "quickshell" / "Scripts" / "tuya"))

import tuya_qr_login as qr

SECRET_KEY = "SUPERSECRETKEY123"


class FakeDevice:
    id = "dev1"
    name = "Lamp"
    local_key = SECRET_KEY
    category = "dj"
    product_name = "Bulb"
    ip = "203.0.113.7"
    local_strategy = {20: {"status_code": "switch_led"}, 21: {"status_code": "work_mode"}}


def fake_sdk(login_results):
    class Login:
        def qr_code(self, client_id, schema, user_code):
            assert client_id == qr.CLIENT_ID and schema == qr.SCHEMA
            if user_code == "bad":
                return {"success": False, "msg": "invalid user code", "code": 1234}
            return {"success": True, "result": {"qrcode": "TOK"}}

        def login_result(self, token, client_id, user_code):
            return login_results.pop(0) if len(login_results) > 1 else login_results[0]

    class Manager:
        def __init__(self, *args):
            self.device_map = {}

        def update_device_cache(self):
            self.device_map = {"dev1": FakeDevice()}

    mod = types.ModuleType("tuya_sharing")
    mod.LoginControl = Login
    mod.Manager = Manager
    return mod


class QrLoginTests(unittest.TestCase):
    def run_main(self, argv, mod, **patches):
        out, err = io.StringIO(), io.StringIO()
        mods = {"tuya_sharing": mod} if mod else {"tuya_sharing": None}
        with mock.patch.dict(sys.modules, mods), mock.patch.object(qr, "show_qr"), \
                mock.patch.object(qr.time, "sleep", lambda s: None), \
                redirect_stdout(out), redirect_stderr(err):
            code = qr.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_writes_devices_json(self):
        ok = (True, {"terminal_id": "t", "endpoint": "e", "access_token": "ATOK", "uid": "UID"})
        mod = fake_sdk([(False, {}), ok])
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "setup"
            code, out, err = self.run_main(["--user-code", "ok", "--out", str(out_dir)], mod)
            self.assertEqual(code, 0, err)
            path = out_dir / "devices.json"
            data = json.loads(path.read_text())
            self.assertEqual(data[0]["id"], "dev1")
            self.assertEqual(data[0]["key"], SECRET_KEY)
            self.assertEqual(data[0]["category"], "dj")
            self.assertEqual(data[0]["mapping"]["20"], {"code": "switch_led"})
            self.assertNotIn("ip", data[0])
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(os.stat(out_dir).st_mode), 0o700)
            for text in (out, err):
                for secret in (SECRET_KEY, "ATOK", "UID"):
                    self.assertNotIn(secret, text)
            self.assertIn("key: yes", out)
            # second run keeps a private backup
            self.run_main(["--user-code", "ok", "--out", str(out_dir)], fake_sdk([ok]))
            bak = out_dir / "devices.json.bak"
            self.assertEqual(stat.S_IMODE(os.stat(bak).st_mode), 0o600)

    def test_import_output_has_no_keys(self):
        fake = {"ok": True, "devices": [{"id": "dev1", "key": SECRET_KEY}]}
        cleaned = qr.strip_keys(fake)
        self.assertNotIn(SECRET_KEY, json.dumps(cleaned))
        self.assertEqual(cleaned["devices"][0]["id"], "dev1")

    def test_missing_sdk_message(self):
        code, out, err = self.run_main(["--user-code", "x"], None)
        self.assertEqual(code, 1)
        self.assertIn("python -m venv --system-site-packages", err)
        self.assertIn("pip install tuya-device-sharing-sdk qrcode", err)

    def test_prompts_for_user_code(self):
        ok = (True, {"terminal_id": "t", "endpoint": "e"})
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("builtins.input", return_value=" ok ") as ask:
            code, out, err = self.run_main(["--out", tmp], fake_sdk([ok]))
            self.assertEqual(code, 0, err)
            ask.assert_called_once()
            self.assertTrue((Path(tmp) / "devices.json").exists())

    def test_empty_prompt_fails(self):
        with mock.patch("builtins.input", return_value="  "):
            code, out, err = self.run_main([], fake_sdk([(False, {})]))
        self.assertEqual(code, 1)
        self.assertIn("User Code is required", err)

    def test_missing_sdk_does_not_prompt(self):
        with mock.patch("builtins.input") as ask:
            code, _, _ = self.run_main([], None)
        self.assertEqual(code, 1)
        ask.assert_not_called()

    def test_invalid_user_code(self):
        code, out, err = self.run_main(["--user-code", "bad"], fake_sdk([(False, {})]))
        self.assertEqual(code, 1)
        self.assertIn("invalid user code", err)

    def test_timeout(self):
        mod = fake_sdk([(False, {})])
        with tempfile.TemporaryDirectory() as tmp:
            code, out, err = self.run_main(
                ["--user-code", "ok", "--out", tmp, "--timeout", "0"], mod)
            self.assertEqual(code, 1)
            self.assertIn("Timed out", err)
            self.assertFalse((Path(tmp) / "devices.json").exists())


class JsonModeTests(unittest.TestCase):
    OK = (True, {"terminal_id": "t", "endpoint": "e", "access_token": "ATOK", "uid": "UID"})

    def run_json(self, argv, mod, qrcode_ok=True, import_result=None):
        out, err = io.StringIO(), io.StringIO()
        mods = {"tuya_sharing": mod}
        matrix = ["101", "010", "101"] if qrcode_ok else None
        result = import_result or {"ok": True, "imported": ["Lamp"], "skipped": []}
        with mock.patch.dict(sys.modules, mods), \
                mock.patch.object(qr, "qr_matrix", return_value=matrix), \
                mock.patch.object(qr, "run_import", return_value=result) as imp, \
                mock.patch.object(qr.time, "sleep", lambda s: None), \
                redirect_stdout(out), redirect_stderr(err):
            code = qr.main(["--json", *argv])
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        return code, events, out.getvalue() + err.getvalue(), imp

    def test_user_code_from_env_not_argv(self):
        seen = []
        mod = fake_sdk([self.OK])
        orig = mod.LoginControl.qr_code

        def spy(self_, client_id, schema, user_code):
            seen.append(user_code)
            return orig(self_, client_id, schema, user_code)

        mod.LoginControl.qr_code = spy
        with mock.patch.dict(os.environ, {qr.USER_CODE_ENV: " envcode "}):
            code, events, _, _ = self.run_json([], mod)
            self.assertNotIn(qr.USER_CODE_ENV, os.environ)  # consumed
        self.assertEqual((code, seen), (0, ["envcode"]))

    def test_sigterm_cleans_up_the_devices_file(self):
        import signal as sig

        paths = []

        def term(path):
            paths.append(Path(path))
            os.kill(os.getpid(), sig.SIGTERM)
            return {"ok": True, "imported": ["Lamp"], "skipped": []}

        old = sig.getsignal(sig.SIGTERM)
        self.addCleanup(sig.signal, sig.SIGTERM, old)
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"tuya_sharing": fake_sdk([self.OK])}), \
                mock.patch.object(qr, "qr_matrix", return_value=["1"]), \
                mock.patch.object(qr, "run_import", side_effect=term), \
                redirect_stdout(out):
            code = qr.main(["--json", "--user-code", "ok"])
        self.assertEqual(code, 130)
        self.assertFalse(paths[0].exists())
        self.assertFalse(paths[0].parent.exists())

    def test_event_sequence_and_no_secrets(self):
        code, events, text, imp = self.run_json(
            ["--user-code", "ok"], fake_sdk([(False, {}), self.OK]))
        self.assertEqual(code, 0)
        self.assertEqual([e["event"] for e in events], ["qr", "waiting", "done"])
        self.assertEqual(events[0]["matrix"], ["101", "010", "101"])
        self.assertEqual(events[2]["devices"], 1)
        for secret in (SECRET_KEY, "ATOK", "UID", "TOK"):
            self.assertNotIn(secret, text)
        # the private temp dir is gone after the import
        path = Path(imp.call_args[0][0])
        self.assertFalse(path.exists())
        self.assertEqual(path.name, "devices.json")

    def test_devices_file_is_private_while_it_exists(self):
        seen = {}

        def spy(path):
            seen["mode"] = stat.S_IMODE(os.stat(path).st_mode)
            seen["dir"] = stat.S_IMODE(os.stat(Path(path).parent).st_mode)
            return {"ok": True, "imported": ["Lamp"], "skipped": []}

        with mock.patch.object(qr, "run_import", side_effect=spy):
            out = io.StringIO()
            with mock.patch.dict(sys.modules, {"tuya_sharing": fake_sdk([self.OK])}), \
                    mock.patch.object(qr, "qr_matrix", return_value=["1"]), \
                    redirect_stdout(out):
                self.assertEqual(qr.main(["--json", "--user-code", "ok"]), 0)
        self.assertEqual(seen, {"mode": 0o600, "dir": 0o700})

    def test_bad_user_code_is_an_error_event(self):
        code, events, text, _ = self.run_json(["--user-code", "bad"], fake_sdk([(False, {})]))
        self.assertEqual(code, 1)
        self.assertEqual(events[-1]["event"], "error")
        self.assertIn("invalid user code", events[-1]["message"])

    def test_missing_qrcode_library_is_an_error_event(self):
        code, events, _, _ = self.run_json(
            ["--user-code", "ok"], fake_sdk([self.OK]), qrcode_ok=False)
        self.assertEqual(code, 1)
        self.assertEqual([e["event"] for e in events], ["error"])
        self.assertIn("qrcode", events[0]["message"])

    def test_timeout_is_an_error_event(self):
        code, events, _, _ = self.run_json(
            ["--user-code", "ok", "--timeout", "0"], fake_sdk([(False, {})]))
        self.assertEqual(code, 1)
        self.assertIn("Timed out", events[-1]["message"])

    def test_missing_sdk_and_missing_code(self):
        code, events, _, _ = self.run_json(["--user-code", "x"], None)
        self.assertEqual((code, events[0]["code"]), (1, "no_sdk"))
        code, events, _, _ = self.run_json([], fake_sdk([self.OK]))
        self.assertEqual((code, events[0]["event"]), (1, "error"))

    def test_import_failure_is_an_error_event(self):
        code, events, _, _ = self.run_json(
            ["--user-code", "ok"], fake_sdk([self.OK]),
            import_result={"ok": True, "imported": [], "skipped": [{"name": "x"}]})
        self.assertEqual(code, 1)
        self.assertEqual(events[-1]["event"], "error")

    def test_qr_matrix_shape(self):
        matrix = qr.qr_matrix("hello")
        if matrix is None:
            self.skipTest("qrcode is not installed")
        self.assertTrue(all(len(row) == len(matrix) for row in matrix))
        self.assertTrue(set("".join(matrix)) <= {"0", "1"})


class SetupTests(unittest.TestCase):
    def test_setup_commands_are_argument_arrays(self):
        venv_cmd, pip_cmd = qr.setup_commands("/tmp/v")
        self.assertEqual(venv_cmd[1:], ["-m", "venv", "--system-site-packages", "/tmp/v"])
        self.assertEqual(pip_cmd[0], "/tmp/v/bin/pip")
        self.assertEqual(pip_cmd[1], "install")
        self.assertIn("tuya-device-sharing-sdk", pip_cmd)
        self.assertIn("qrcode", pip_cmd)

    def test_clear_flag_only_when_requested(self):
        self.assertNotIn("--clear", qr.setup_commands("/tmp/v")[0])
        cmd = qr.setup_commands("/tmp/v", clear=True)[0]
        self.assertEqual(cmd[1:], ["-m", "venv", "--clear", "--system-site-packages", "/tmp/v"])

    def test_venv_is_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(qr.venv_is_broken(tmp))  # dir without an interpreter
            self.assertFalse(qr.venv_is_broken(os.path.join(tmp, "missing")))
            ok = types.SimpleNamespace(returncode=0)
            with mock.patch.object(qr.subprocess, "run", return_value=ok):
                self.assertFalse(qr.venv_is_broken(tmp))

    def test_setup_recreates_a_broken_venv(self):
        with mock.patch.object(qr, "venv_is_broken", return_value=True):
            code, calls, _ = self.run_setup([0, 0])
        self.assertIn("--clear", calls[0])
        with mock.patch.object(qr, "venv_is_broken", return_value=False):
            code, calls, _ = self.run_setup([0, 0])
        self.assertNotIn("--clear", calls[0])

    def run_setup(self, returncodes):
        calls = []
        codes = list(returncodes)

        def runner(cmd, **kwargs):
            calls.append(cmd)
            return types.SimpleNamespace(returncode=codes.pop(0), stdout="", stderr="boom\nlast line")

        out = io.StringIO()
        with redirect_stdout(out):
            code = qr.run_setup(runner)
        return code, calls, [json.loads(line) for line in out.getvalue().splitlines()]

    def test_setup_success_emits_progress(self):
        code, calls, events = self.run_setup([0, 0])
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 2)
        self.assertTrue(all(isinstance(c, list) for c in calls))
        self.assertEqual([e["event"] for e in events], ["setup", "setup", "setup_done"])

    def test_setup_failure_stops_and_reports(self):
        code, calls, events = self.run_setup([0, 1])
        self.assertEqual(code, 1)
        self.assertEqual(events[-1]["event"], "error")
        self.assertIn("last line", events[-1]["message"])

    def test_setup_cli_flag_runs_setup(self):
        with mock.patch.object(qr, "run_setup", return_value=0) as run:
            self.assertEqual(qr.main(["--setup"]), 0)
        run.assert_called_once()

    def test_check_reports_ready_interpreter(self):
        out = io.StringIO()
        with mock.patch.object(qr, "_has_sdk", side_effect=[False]), \
                mock.patch.object(qr.os.path, "exists", return_value=False), \
                redirect_stdout(out):
            qr.run_check()
        event = json.loads(out.getvalue())
        self.assertEqual((event["event"], event["ready"]), ("check", False))
        self.assertTrue(event["python"].endswith("tuya-sdk/bin/python"))


class ShowQrTests(unittest.TestCase):
    def test_partial_render_does_not_print_a_second_qr(self):
        out = io.StringIO()
        with mock.patch.object(qr, "_ascii_qr", return_value=None), \
                mock.patch.object(qr, "_qrencode_qr", return_value="QRENCODE\n"), \
                redirect_stdout(out):
            qr.show_qr("x")
        self.assertEqual(out.getvalue(), "QRENCODE\n")

    def test_ascii_failure_prints_nothing_itself(self):
        fake = types.ModuleType("qrcode")

        class Broken:
            def __init__(self, **kw):
                pass

            def add_data(self, c):
                pass

            def make(self, fit=True):
                pass

            def print_ascii(self, out=None, invert=False):
                out.write("PARTIAL")
                raise RuntimeError("boom")

        fake.QRCode = Broken
        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"qrcode": fake}), redirect_stdout(out):
            self.assertIsNone(qr._ascii_qr("x"))
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
