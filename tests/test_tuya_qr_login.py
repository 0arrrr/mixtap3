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


if __name__ == "__main__":
    unittest.main()
