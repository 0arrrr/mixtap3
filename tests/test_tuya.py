import io
import json
import os
import stat
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "config" / "quickshell" / "Scripts"
THEME_DIR = SCRIPTS_DIR / "theme"

sys.path.insert(0, str(SCRIPTS_DIR / "tuya"))
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(THEME_DIR))

import mixtap3_tuya as tuya
from theme_appliers import tuya as tuya_applier

FAKE_STATE = {}  # device id -> state used by the fake devices
CALLS = []  # (device id, method, args)
DISCOVERY = {}  # device id -> (ip, version) the fake LAN scan finds
BAD_ADDRESSES = set()  # addresses that do not answer
FIND_CALLS = []  # device ids passed to find_device
UNREACHABLE = {"Error": "Network Error: Unable to Connect", "Err": "901"}


class FakeBase:
    def __init__(self, dev_id, address=None, local_key="", **kwargs):
        self.id = dev_id
        self.address = address
        self.version = kwargs.get("version")
        self.kwargs = kwargs
        if address == "Auto" and dev_id in DISCOVERY:
            self.address, self.version = DISCOVERY[dev_id]
        CALLS.append((dev_id, "init", (kwargs.get("persist"),)))

    def _rec(self, name, *args):
        CALLS.append((self.id, name, args))
        return {"ok": True}

    def close(self):
        CALLS.append((self.id, "close", ()))


class FakeBulb(FakeBase):
    def state(self):
        if self.address in BAD_ADDRESSES:
            return dict(UNREACHABLE)
        st = FAKE_STATE[self.id]
        if "Error" in st:
            return dict(st)
        return dict(st)

    def get_brightness_percentage(self, state=None):
        return state["brightness"]

    def colour_rgb(self, state=None):
        return state["rgb"]

    def turn_on(self):
        return self._rec("turn_on")

    def turn_off(self):
        return self._rec("turn_off")

    def set_colour(self, r, g, b):
        return self._rec("set_colour", r, g, b)

    def set_brightness_percentage(self, pct):
        return self._rec("set_brightness_percentage", pct)

    def set_white_percentage(self, brightness, temp):
        return self._rec("set_white_percentage", brightness, temp)


class FakeDevice(FakeBase):
    def status(self):
        if self.address in BAD_ADDRESSES:
            return dict(UNREACHABLE)
        return FAKE_STATE[self.id]

    def set_value(self, dp, value):
        return self._rec("set_value", dp, value)


def fake_find_device(dev_id=None, address=None):
    FIND_CALLS.append(dev_id)
    if dev_id in DISCOVERY:
        ip, version = DISCOVERY[dev_id]
        return {"ip": ip, "version": str(version), "id": dev_id}
    return {"ip": None, "version": None, "id": None}


FAKE_MODULE = types.SimpleNamespace(
    BulbDevice=FakeBulb, Device=FakeDevice, find_device=fake_find_device
)

WIZARD = [
    {
        "name": "Lamp",
        "id": "L1",
        "key": "k1",
        "category": "dj",
        "version": "3.4",
        "mapping": {"20": {"code": "switch_led"}},
    },
    {
        "name": "Robot",
        "id": "V1",
        "key": "k2",
        "category": "sd",
        "mapping": {
            "1": {"code": "switch_go"},
            "4": {"code": "mode"},
            "8": {"code": "status"},
            "9": {"code": "electricity_left"},
            "10": {"code": "suction"},
            "11": {"code": "pause"},
            "12": {"code": "switch_charge"},
        },
    },
    {"name": "Plug", "id": "P1", "key": "k3", "category": "cz"},
]
SNAPSHOT = {
    "devices": [
        {"id": "L1", "ip": "10.0.0.5", "ver": "3.3"},
        {"id": "V1", "ip": "10.0.0.6", "ver": "3.5"},
    ]
}


def light(name="Luz", dev_id="L1"):
    return {"name": name, "type": "light", "id": dev_id, "key": "k", "ip": "1.2.3.4",
            "version": 3.3}


def vacuum(dps=None, name="Robot", dev_id="V1"):
    dev = {"name": name, "type": "vacuum", "id": dev_id, "key": "k", "ip": "Auto",
           "version": 3.3}
    if dps is not None:
        dev["dps"] = dps
    return dev


class TuyaTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.cfg = self.dir / "cfg" / "tuya.json"
        self.sync_color = self.dir / "cache" / "tuya_sync_color"
        env = mock.patch.dict(
            os.environ,
            {
                "MIXTAP3_TUYA_CONFIG": str(self.cfg),
                "MIXTAP3_TUYA_SYNC_COLOR": str(self.sync_color),
            },
        )
        env.start()
        self.addCleanup(env.stop)
        mod = mock.patch.dict(sys.modules, {"tinytuya": FAKE_MODULE})
        mod.start()
        self.addCleanup(mod.stop)
        settle = mock.patch.object(tuya, "SETTLE_SECONDS", 0)
        settle.start()
        self.addCleanup(settle.stop)
        FAKE_STATE.clear()
        CALLS.clear()
        DISCOVERY.clear()
        BAD_ADDRESSES.clear()
        FIND_CALLS.clear()

    def write_config(self, devices, sync_theme=True, **extra):
        tuya.save_config(
            {"version": 1, "sync_theme": sync_theme, "devices": devices, **extra},
            str(self.cfg),
        )

    def run_cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = tuya.main(list(argv))
        return code, json.loads(out.getvalue())

    def calls(self, name=None):
        return [c for c in CALLS if name is None or c[1] == name]


class ImportTests(TuyaTestCase):
    def write_wizard(self, snapshot=True):
        path = self.dir / "devices.json"
        path.write_text(json.dumps(WIZARD), encoding="utf-8")
        if snapshot:
            (self.dir / "snapshot.json").write_text(json.dumps(SNAPSHOT), encoding="utf-8")
        return str(path)

    def test_import_classifies_and_maps(self):
        code, data = self.run_cli("import", self.write_wizard())
        self.assertEqual(code, 0)
        self.assertEqual(data["imported"], ["Lamp", "Robot"])
        self.assertEqual(data["skipped"], [{"name": "Plug", "category": "cz"}])
        config = json.loads(self.cfg.read_text())
        lamp, robot = config["devices"]
        self.assertEqual((lamp["type"], lamp["ip"], lamp["version"]), ("light", "10.0.0.5", 3.3))
        self.assertEqual(robot["version"], 3.5)
        self.assertEqual(
            robot["dps"],
            {"power_go": "1", "mode": "4", "status": "8", "battery": "9",
             "suction": "10", "pause": "11", "charge": "12"},
        )

    def test_import_without_snapshot_or_mapping_uses_defaults(self):
        wizard = [{"name": "R", "id": "V9", "key": "k", "category": "sd", "version": 3.4}]
        path = self.dir / "devices.json"
        path.write_text(json.dumps(wizard), encoding="utf-8")
        self.run_cli("import", str(path))
        dev = json.loads(self.cfg.read_text())["devices"][0]
        self.assertEqual(dev["ip"], "Auto")
        self.assertEqual(dev["version"], 3.4)
        self.assertEqual(dev["dps"], tuya.DEFAULT_VACUUM_DPS)

    def test_import_merges_and_keeps_names_and_sync_theme(self):
        self.write_config([light("Salon", "L1")], sync_theme=False)
        self.run_cli("import", self.write_wizard())
        config = json.loads(self.cfg.read_text())
        self.assertFalse(config["sync_theme"])
        self.assertEqual([d["name"] for d in config["devices"]], ["Salon", "Robot"])
        self.assertEqual(config["devices"][0]["key"], "k1")  # updated key

    def test_new_config_does_not_sync_theme_by_default(self):
        self.run_cli("import", self.write_wizard())
        self.assertFalse(json.loads(self.cfg.read_text())["sync_theme"])

    def test_config_is_private(self):
        self.run_cli("import", self.write_wizard())
        mode = stat.S_IMODE(os.stat(self.cfg).st_mode)
        self.assertEqual(mode, 0o600)

    def test_import_bad_path(self):
        code, data = self.run_cli("import", str(self.dir / "nope.json"))
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])


class StatusTests(TuyaTestCase):
    def test_status_shapes_and_offline(self):
        self.write_config(
            [light("Luz", "L1"), light("Off", "L2"),
             vacuum({"power_go": "2", "mode": "3", "status": "5", "battery": "6",
                     "suction": "9", "pause": None, "charge": None})]
        )
        FAKE_STATE["L1"] = {"is_on": True, "mode": "colour", "brightness": 49.6,
                            "rgb": (255, 0, 128)}
        FAKE_STATE["L2"] = {"Error": "Network Error: Unable to Connect", "Err": "901"}
        FAKE_STATE["V1"] = {"dps": {"2": False, "5": "smart", "6": 80, "9": "gentle"}}
        code, data = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertTrue(data["installed"])
        self.assertTrue(data["configured"])
        self.assertEqual(data["config_path"], str(self.cfg))
        lamp, off, robot = data["devices"]
        self.assertEqual(
            lamp,
            {"name": "Luz", "type": "light", "online": True, "on": True,
             "mode": "colour", "brightness": 50, "color": "#ff0080"},
        )
        self.assertFalse(off["online"])
        self.assertIn("Unable to Connect", off["error"])
        self.assertEqual(
            robot,
            {"name": "Robot", "type": "vacuum", "online": True, "status": "smart",
             "cleaning": True, "battery": 80, "suction": "gentle"},
        )

    def test_status_unconfigured(self):
        code, data = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertFalse(data["configured"])
        self.assertEqual(data["devices"], [])

    def test_missing_tinytuya(self):
        self.write_config([light()])
        with mock.patch.dict(sys.modules, {"tinytuya": None}):
            code, data = self.run_cli("status")
            self.assertEqual(code, 0)
            self.assertFalse(data["installed"])
            self.assertFalse(data["devices"][0]["online"])
            code, data = self.run_cli("light", "on")
            self.assertEqual(code, 1)
            self.assertEqual(
                data["error"], "tinytuya is not installed (install python-tinytuya)"
            )


class LightTests(TuyaTestCase):
    def setUp(self):
        super().setUp()
        self.write_config([light("A", "L1"), light("B", "L2")])
        for dev_id in ("L1", "L2"):
            FAKE_STATE[dev_id] = {"is_on": True, "mode": "white", "brightness": 10,
                                  "rgb": (0, 0, 0)}

    def test_color_targets_one_device(self):
        code, data = self.run_cli("light", "--device", "b", "color", "#102030")
        self.assertEqual(code, 0)
        self.assertEqual([d["name"] for d in data["devices"]], ["B"])
        self.assertEqual(self.calls("set_colour"), [("L2", "set_colour", (16, 32, 48))])
        self.assertTrue(self.calls("close"))

    def test_device_name_starting_with_dash(self):
        self.write_config([light("-night", "L1"), light("B", "L2")])
        code, data = self.run_cli("light", "--device=-night", "off")
        self.assertEqual(code, 0)
        self.assertEqual([d["name"] for d in data["devices"]], ["-night"])
        self.assertEqual(self.calls("turn_off"), [("L1", "turn_off", ())])

    def test_vacuum_device_name_starting_with_dash(self):
        self.write_config([vacuum(name="-robot")])
        FAKE_STATE["V1"] = {"dps": {"2": False, "5": "standby"}}
        code, data = self.run_cli("vacuum", "--device=-robot", "start")
        self.assertEqual(code, 0)
        self.assertEqual(data["devices"][0]["name"], "-robot")

    def test_one_persistent_connection_per_command(self):
        self.run_cli("light", "--device", "A", "color", "#102030")
        self.assertEqual(self.calls("init"), [("L1", "init", (True,))])
        # turn_on and set_colour share the handle, which is closed once.
        self.assertEqual(len(self.calls("close")), 1)

    def test_handle_closed_when_the_action_fails(self):
        with mock.patch.object(FakeBulb, "turn_on", return_value={"Error": "boom"}):
            code, _ = self.run_cli("light", "--device", "A", "on")
        self.assertEqual(code, 1)
        self.assertEqual(len(self.calls("close")), 1)

    def test_all_lights_by_default(self):
        self.run_cli("light", "brightness", "40")
        self.assertEqual(len(self.calls("set_brightness_percentage")), 2)

    def test_toggle(self):
        FAKE_STATE["L1"]["is_on"] = False
        self.run_cli("light", "toggle")
        self.assertEqual(self.calls("turn_on")[0][0], "L1")
        self.assertEqual(self.calls("turn_off")[0][0], "L2")

    def test_white_temp(self):
        self.run_cli("light", "--device", "A", "white", "--temp", "20")
        self.assertEqual(self.calls("set_white_percentage"),
                         [("L1", "set_white_percentage", (100, 20))])

    def test_errors(self):
        code, data = self.run_cli("light", "--device", "zzz", "on")
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        code, _ = self.run_cli("light", "color", "nothex")
        self.assertEqual(code, 1)
        code, _ = self.run_cli("light", "bogus")
        self.assertEqual(code, 1)


class DiscoveryTests(TuyaTestCase):
    def saved(self):
        return json.loads(self.cfg.read_text())

    def test_auto_device_gets_ip_and_version_cached_after_status(self):
        self.write_config([light("Luz", "L1"), vacuum()], sync_theme=False)
        FAKE_STATE["L1"] = {"is_on": True, "mode": "white", "brightness": 10, "rgb": (0, 0, 0)}
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        DISCOVERY["V1"] = ("192.168.1.9", 3.4)
        code, data = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertTrue(all(d["online"] for d in data["devices"]))
        config = self.saved()
        lamp, robot = config["devices"]
        self.assertEqual((robot["ip"], robot["version"]), ("192.168.1.9", 3.4))
        self.assertEqual((lamp["ip"], lamp["version"]), ("1.2.3.4", 3.3))
        self.assertFalse(config["sync_theme"])
        self.assertEqual(config["devices"][1]["name"], "Robot")
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg).st_mode), 0o600)

    def test_status_always_uses_the_long_deadline(self):
        deadlines = []
        real = tuya._in_threads

        def spy(items, worker, deadline):
            deadlines.append(deadline)
            return real(items, worker, deadline)

        self.write_config([light()])
        FAKE_STATE["L1"] = {"is_on": True, "mode": "white", "brightness": 1, "rgb": (0, 0, 0)}
        with mock.patch.object(tuya, "_in_threads", spy):
            self.run_cli("status")
            self.write_config([light(), vacuum()])
            FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
            self.run_cli("status")
        self.assertEqual(deadlines, [tuya.COMMAND_DEADLINE] * 2)
        self.assertLess(tuya.COMMAND_DEADLINE, 9)

    def test_command_caches_address(self):
        self.write_config([vacuum()])
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        DISCOVERY["V1"] = ("192.168.1.9", 3.3)
        code, _ = self.run_cli("vacuum", "start")
        self.assertEqual(code, 0)
        self.assertEqual(self.saved()["devices"][0]["ip"], "192.168.1.9")

    def test_not_found_has_clear_error(self):
        self.write_config([vacuum()])
        with mock.patch.object(FakeDevice, "__init__", side_effect=RuntimeError("x")):
            _, data = self.run_cli("status")
        self.assertEqual(data["devices"][0]["error"], tuya.NOT_FOUND_MESSAGE)
        self.assertEqual(self.saved()["devices"][0]["ip"], "Auto")

    def test_fixed_ip_failure_rediscovers_retries_and_persists(self):
        dev = vacuum()
        dev.update(ip="10.0.0.1", version=3.3)
        self.write_config([dev, light("Luz", "L1")])
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        FAKE_STATE["L1"] = {"is_on": True, "mode": "white", "brightness": 1, "rgb": (0, 0, 0)}
        BAD_ADDRESSES.add("10.0.0.1")
        DISCOVERY["V1"] = ("10.0.0.7", 3.5)
        _, data = self.run_cli("status")
        self.assertTrue(data["devices"][0]["online"])
        self.assertEqual(FIND_CALLS, ["V1"])  # once, and not for the healthy lamp
        robot, lamp = self.saved()["devices"]
        self.assertEqual((robot["ip"], robot["version"]), ("10.0.0.7", 3.5))
        self.assertEqual(lamp["ip"], "1.2.3.4")

    def test_fixed_ip_command_failure_rediscovers(self):
        dev = vacuum()
        dev.update(ip="10.0.0.1")
        self.write_config([dev])
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        BAD_ADDRESSES.add("10.0.0.1")
        DISCOVERY["V1"] = ("10.0.0.7", 3.3)
        code, _ = self.run_cli("vacuum", "start")
        self.assertEqual(code, 0)
        self.assertEqual(self.saved()["devices"][0]["ip"], "10.0.0.7")

    def test_fixed_ip_failure_without_new_address_does_not_loop(self):
        dev = vacuum()
        dev.update(ip="10.0.0.1")
        self.write_config([dev])
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        BAD_ADDRESSES.add("10.0.0.1")
        DISCOVERY["V1"] = ("10.0.0.1", 3.3)  # same address: nothing to retry
        _, data = self.run_cli("status")
        self.assertFalse(data["devices"][0]["online"])
        self.assertEqual(FIND_CALLS, ["V1"])
        self.assertEqual(len(self.calls("init")), 1)
        self.assertEqual(self.saved()["devices"][0]["ip"], "10.0.0.1")

    def fixed_vacuum(self):
        dev = vacuum()
        dev.update(ip="10.0.0.1")
        self.write_config([dev])
        DISCOVERY["V1"] = ("10.0.0.7", 3.3)
        BAD_ADDRESSES.add("10.0.0.1")

    def test_heal_skipped_on_key_error(self):
        self.fixed_vacuum()
        FAKE_STATE["V1"] = {"Error": "Check device key or version", "Err": "914"}
        BAD_ADDRESSES.clear()
        _, data = self.run_cli("status")
        self.assertEqual(FIND_CALLS, [])
        self.assertEqual(data["devices"][0]["error"], "Check device key or version")

    def test_heal_skipped_on_mapping_error_and_action_not_resent(self):
        self.write_config([dict(vacuum({"power_go": None, "mode": None, "status": "5",
                                        "battery": None, "suction": None, "pause": None,
                                        "charge": None}), ip="10.0.0.1")])
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        DISCOVERY["V1"] = ("10.0.0.7", 3.3)
        code, data = self.run_cli("vacuum", "start")
        self.assertEqual(code, 1)
        self.assertEqual(FIND_CALLS, [])
        self.assertEqual(len(self.calls("init")), 1)

    def test_action_failing_after_connect_is_not_retried(self):
        self.fixed_vacuum()
        BAD_ADDRESSES.clear()
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        error = {"Error": "Check device key or version", "Err": "914"}
        with mock.patch.object(FakeDevice, "set_value", return_value=error):
            code, data = self.run_cli("vacuum", "start")
        self.assertEqual(code, 1)
        self.assertEqual(data["error"], "Check device key or version")
        self.assertEqual(FIND_CALLS, [])
        self.assertEqual(len(self.calls("init")), 1)

    def test_heal_without_new_address_keeps_original_error(self):
        self.fixed_vacuum()
        DISCOVERY.clear()
        _, data = self.run_cli("status")
        self.assertIn("Unable to Connect", data["devices"][0]["error"])

    def test_missing_version_is_not_recorded(self):
        self.write_config([vacuum()])
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        for version in (None, 0, "bad"):
            with self.subTest(version=version):
                DISCOVERY["V1"] = ("192.168.1.9", version)
                self.run_cli("status")
                self.assertEqual(self.saved()["devices"][0]["ip"], "Auto")

    def test_config_and_persist_do_not_revert_each_other(self):
        import threading
        import time

        self.write_config([vacuum()], sync_theme=False)
        tuya._record_discovery("V1", "192.168.1.9", 3.4)
        with tuya._ConfigLock():
            threads = [
                threading.Thread(target=tuya._persist_discoveries),
                threading.Thread(
                    target=lambda: self.run_cli("config", "sync_mode", "complementary")
                ),
            ]
            for thread in threads:
                thread.start()
            time.sleep(0.3)
            self.assertEqual(self.saved()["devices"][0]["ip"], "Auto")  # both wait
        for thread in threads:
            thread.join(10)
        config = self.saved()
        self.assertEqual(config["devices"][0]["ip"], "192.168.1.9")
        self.assertEqual(config["sync_mode"], "complementary")

    def test_persist_failure_does_not_break_status(self):
        self.write_config([vacuum()])
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}
        DISCOVERY["V1"] = ("192.168.1.9", 3.3)
        with mock.patch.object(tuya, "save_config", side_effect=tuya.TuyaError("disk")):
            code, data = self.run_cli("status")
        self.assertEqual(code, 0)
        self.assertTrue(data["devices"][0]["online"])
        self.assertEqual(self.saved()["devices"][0]["ip"], "Auto")

    def test_import_resolves_auto_devices(self):
        wizard = [{"name": "R", "id": "V9", "key": "k", "category": "sd"},
                  {"name": "Gone", "id": "V8", "key": "k", "category": "sd"}]
        path = self.dir / "devices.json"
        path.write_text(json.dumps(wizard), encoding="utf-8")
        DISCOVERY["V9"] = ("192.168.1.20", 3.4)
        code, _ = self.run_cli("import", str(path))
        self.assertEqual(code, 0)
        found, missing = self.saved()["devices"]
        self.assertEqual((found["ip"], found["version"]), ("192.168.1.20", 3.4))
        self.assertEqual((missing["ip"], missing["version"]), ("Auto", 3.3))
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg).st_mode), 0o600)


class VacuumTests(TuyaTestCase):
    MAPPED = {"power_go": "2", "mode": "3", "status": "5", "battery": "6",
              "suction": "9", "pause": "7", "charge": "8"}

    def prepare(self, dps):
        self.write_config([vacuum(dps)])
        FAKE_STATE["V1"] = {"dps": {"5": "standby"}}

    def values(self):
        return [c[2] for c in self.calls("set_value")]

    def test_start(self):
        self.prepare(self.MAPPED)
        code, data = self.run_cli("vacuum", "start")
        self.assertEqual(code, 0)
        self.assertEqual(self.values(), [("2", True)])
        self.assertEqual(data["devices"][0]["status"], "standby")

    def test_pause_and_dock_with_mapped_dps(self):
        self.prepare(self.MAPPED)
        self.run_cli("vacuum", "pause")
        self.run_cli("vacuum", "dock")
        self.assertEqual(self.values(), [("7", True), ("8", True)])

    def test_pause_and_dock_without_mapped_dps(self):
        self.prepare(None)
        self.run_cli("vacuum", "pause")
        self.run_cli("vacuum", "dock")
        self.assertEqual(self.values(), [("2", False), ("3", "chargego")])

    def test_suction(self):
        self.prepare(self.MAPPED)
        self.run_cli("vacuum", "suction", "strong")
        self.assertEqual(self.values(), [("9", "strong")])
        code, _ = self.run_cli("vacuum", "suction")
        self.assertEqual(code, 1)


class SyncThemeTests(TuyaTestCase):
    def setUp(self):
        super().setUp()
        FAKE_STATE["L1"] = {"is_on": True, "mode": "white", "brightness": 1, "rgb": (0, 0, 0)}
        FAKE_STATE["L2"] = {"is_on": False, "mode": "white", "brightness": 1, "rgb": (0, 0, 0)}

    def test_skips_lights_that_are_off(self):
        self.write_config([light("On", "L1"), light("Off", "L2")])
        code, data = self.run_cli("sync-theme", "--color", "#ff0000")
        self.assertEqual(code, 0)
        self.assertEqual((data["synced"], data["skipped"]), (["On"], ["Off"]))
        self.assertEqual(self.calls("set_colour"), [("L1", "set_colour", (255, 0, 0))])
        self.assertFalse(self.calls("turn_on"))

    def test_color_by_hand_ignores_the_state_file(self):
        self.write_config([light("On", "L1")])
        self.sync_color.parent.mkdir(parents=True)
        self.sync_color.write_text("#00ff00\n")
        self.run_cli("sync-theme", "--color", "#ff0000")
        self.assertEqual(self.calls("set_colour"), [("L1", "set_colour", (255, 0, 0))])

    def test_latest_colour_from_state_file_wins(self):
        self.write_config([light("On", "L1")])
        self.sync_color.parent.mkdir(parents=True)
        self.sync_color.write_text("#00ff00\n")
        _, data = self.run_cli("sync-theme", "--color", "#ff0000", "--latest")
        self.assertEqual(data["synced"], ["On"])
        self.assertEqual(self.calls("set_colour"), [("L1", "set_colour", (0, 255, 0))])
        self.assertEqual(self.calls("init"), [("L1", "init", (True,))])

    def test_latest_falls_back_to_color_argument(self):
        self.write_config([light("On", "L1")])
        self.run_cli("sync-theme", "--color", "#ff0000", "--latest")
        self.assertEqual(self.calls("set_colour"), [("L1", "set_colour", (255, 0, 0))])

    def test_exits_early_when_colour_already_applied(self):
        self.write_config([light("On", "L1")])
        self.sync_color.parent.mkdir(parents=True)
        self.sync_color.write_text("#00ff00\n")
        self.run_cli("sync-theme", "--color", "#ff0000", "--latest")
        CALLS.clear()
        _, data = self.run_cli("sync-theme", "--color", "#ff0000", "--latest")
        self.assertTrue(data["already_applied"])
        self.assertFalse(CALLS)
        # a newer colour is applied again
        self.sync_color.write_text("#0000ff\n")
        _, data = self.run_cli("sync-theme", "--color", "#ff0000", "--latest")
        self.assertEqual(data["synced"], ["On"])

    def test_lock_serialises_helpers_and_latest_is_read_after_waiting(self):
        import fcntl
        import threading

        self.write_config([light("On", "L1")])
        self.sync_color.parent.mkdir(parents=True)
        self.sync_color.write_text("#111111\n")
        lock_fd = os.open(str(self.sync_color) + ".lock", os.O_RDWR | os.O_CREAT)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        results = []
        thread = threading.Thread(
            target=lambda: results.append(
                self.run_cli("sync-theme", "--color", "#111111", "--latest")
            )
        )
        thread.start()
        thread.join(0.4)
        self.assertTrue(thread.is_alive())  # blocked on the lock
        self.assertFalse(CALLS)
        self.sync_color.write_text("#222222\n")  # a newer theme arrives meanwhile
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results[0][1]["synced"], ["On"])
        self.assertEqual(self.calls("set_colour"), [("L1", "set_colour", (34, 34, 34))])

    def test_lock_timeout_is_an_error(self):
        import fcntl

        self.write_config([light("On", "L1")])
        self.sync_color.parent.mkdir(parents=True)
        lock_fd = os.open(str(self.sync_color) + ".lock", os.O_RDWR | os.O_CREAT)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        try:
            with mock.patch.object(tuya, "SYNC_LOCK_TIMEOUT", 0.2):
                code, data = self.run_cli("sync-theme", "--color", "#ff0000", "--latest")
        finally:
            os.close(lock_fd)
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertFalse(CALLS)

    def test_respects_sync_theme_setting(self):
        self.write_config([light("On", "L1")], sync_theme=False)
        _, data = self.run_cli("sync-theme", "--color", "#ff0000")
        self.assertEqual((data["synced"], data["skipped"]), ([], ["On"]))
        self.assertFalse(CALLS)
        _, data = self.run_cli("sync-theme", "--color", "#ff0000", "--force")
        self.assertEqual(data["synced"], ["On"])

    def test_config_command(self):
        self.write_config([light()], sync_theme=False)
        code, data = self.run_cli("config", "sync_theme", "on")
        self.assertEqual(code, 0)
        self.assertTrue(data["sync_theme"])
        self.assertTrue(json.loads(self.cfg.read_text())["sync_theme"])


class ColourModeTests(TuyaTestCase):
    def setUp(self):
        super().setUp()
        FAKE_STATE["L1"] = {"is_on": True, "mode": "white", "brightness": 1, "rgb": (0, 0, 0)}

    def test_old_config_keeps_wallpaper_behaviour(self):
        self.write_config([light()])
        config = tuya.load_config()
        self.assertEqual(config["sync_mode"], "wallpaper")
        self.assertTrue(config["off_on_shutdown"])
        _, data = self.run_cli("status")
        self.assertEqual(data["sync_mode"], "wallpaper")
        self.assertEqual(data["custom_color"], tuya.DEFAULT_CUSTOM_COLOR)
        self.assertTrue(data["off_on_shutdown"])

    def test_invalid_stored_values_fall_back(self):
        self.write_config([light()], sync_mode="rainbow", custom_color="nope")
        config = tuya.load_config()
        self.assertEqual(config["sync_mode"], "wallpaper")
        self.assertEqual(config["custom_color"], tuya.DEFAULT_CUSTOM_COLOR)

    def test_sync_mode_validation(self):
        self.write_config([light()], sync_theme=False)
        code, data = self.run_cli("config", "sync_mode", "rainbow")
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        code, data = self.run_cli("config", "sync_mode", "complementary")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(self.cfg.read_text())["sync_mode"], "complementary")

    def test_custom_color_validation_and_normalising(self):
        self.write_config([light()], sync_theme=False)
        code, data = self.run_cli("config", "custom_color", "zzz")
        self.assertEqual(code, 1)
        code, data = self.run_cli("config", "custom_color", "#F0a")
        self.assertEqual(code, 0)
        self.assertEqual(data["custom_color"], "#ff00aa")
        self.assertFalse(self.calls("set_colour"))  # sync is off: nothing pushed

    def test_on_off_settings_reject_other_values(self):
        self.write_config([light()])
        code, data = self.run_cli("config", "off_on_shutdown", "maybe")
        self.assertEqual(code, 1)
        code, data = self.run_cli("config", "off_on_shutdown", "off")
        self.assertFalse(json.loads(self.cfg.read_text())["off_on_shutdown"])

    def test_custom_colour_is_applied_right_away(self):
        self.write_config([light("On", "L1")], sync_mode="custom")
        code, data = self.run_cli("config", "custom_color", "#102030")
        self.assertEqual(code, 0)
        self.assertEqual(data["synced"], ["On"])
        self.assertEqual(self.calls("set_colour"), [("L1", "set_colour", (16, 32, 48))])

    def test_choosing_custom_mode_applies_the_colour(self):
        self.write_config([light("On", "L1")], custom_color="#0000ff")
        self.run_cli("config", "sync_mode", "custom")
        self.assertEqual(self.calls("set_colour"), [("L1", "set_colour", (0, 0, 255))])

    def test_failing_lamp_does_not_fail_the_setting(self):
        self.write_config([light("On", "L1")], sync_mode="custom")
        with mock.patch.object(tuya, "cmd_sync_theme", side_effect=RuntimeError("x")):
            code, data = self.run_cli("config", "custom_color", "#102030")
        self.assertEqual(code, 0)
        self.assertEqual(data["synced"], [])
        self.assertEqual(json.loads(self.cfg.read_text())["custom_color"], "#102030")


class ShutdownHookTests(TuyaTestCase):
    def setUp(self):
        super().setUp()
        FAKE_STATE["L1"] = {"is_on": True, "mode": "white", "brightness": 1, "rgb": (0, 0, 0)}
        FAKE_STATE["L2"] = {"is_on": True, "mode": "white", "brightness": 1, "rgb": (0, 0, 0)}

    def hook(self, stopping=True):
        with mock.patch.object(tuya, "system_is_stopping", return_value=stopping):
            return self.run_cli("shutdown-hook")

    def test_turns_every_light_off_when_stopping(self):
        self.write_config([light("A", "L1"), light("B", "L2"), vacuum()])
        code, data = self.hook()
        self.assertEqual(code, 0)
        self.assertEqual(sorted(data["off"]), ["A", "B"])
        self.assertEqual(sorted(c[0] for c in self.calls("turn_off")), ["L1", "L2"])

    def test_does_nothing_when_not_shutting_down(self):
        self.write_config([light("A", "L1")])
        code, data = self.hook(stopping=False)
        self.assertEqual(code, 0)
        self.assertFalse(self.calls())

    def test_respects_the_setting(self):
        self.write_config([light("A", "L1")], off_on_shutdown=False)
        code, data = self.hook()
        self.assertEqual(code, 0)
        self.assertFalse(self.calls())

    def test_never_fails(self):
        self.cfg.parent.mkdir(parents=True)
        self.cfg.write_text("{nope", encoding="utf-8")
        code, data = self.hook()
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.write_config([light("A", "L1")])
        with mock.patch.dict(sys.modules, {"tinytuya": None}):
            code, data = self.hook()
        self.assertEqual(code, 0)

    def test_offline_light_is_not_reported_off(self):
        self.write_config([light("A", "L1")])
        with mock.patch.object(tuya, "_open", side_effect=OSError("down")):
            code, data = self.hook()
        self.assertEqual((code, data["off"]), (0, []))

    def test_system_is_stopping_detection(self):
        def fake(output):
            def run(cmd, **kwargs):
                text = output.get(cmd[1], "")
                return types.SimpleNamespace(stdout=text, returncode=0)
            return run

        self.assertTrue(tuya.system_is_stopping(fake({"is-system-running": "stopping\n"})))
        self.assertFalse(tuya.system_is_stopping(fake({"is-system-running": "running\n"})))
        jobs = "123 poweroff.target start waiting\n"
        self.assertTrue(
            tuya.system_is_stopping(fake({"is-system-running": "running\n", "list-jobs": jobs}))
        )
        self.assertFalse(
            tuya.system_is_stopping(mock.Mock(side_effect=OSError), exists=lambda p: False)
        )

    def test_system_is_stopping_falls_back_without_a_bus(self):
        no_bus = lambda cmd, **kw: types.SimpleNamespace(stdout="", returncode=1)  # noqa: E731
        self.assertFalse(tuya.system_is_stopping(no_bus, exists=lambda p: False))
        self.assertTrue(
            tuya.system_is_stopping(no_bus, exists=lambda p: p == "/run/nologin")
        )
        self.assertTrue(
            tuya.system_is_stopping(
                mock.Mock(side_effect=OSError),
                exists=lambda p: p == "/run/systemd/shutdown/scheduled",
            )
        )

    def test_system_is_stopping_uses_argument_arrays(self):
        run = mock.Mock(return_value=types.SimpleNamespace(stdout="running", returncode=0))
        tuya.system_is_stopping(run)
        self.assertEqual(run.call_args_list[0][0][0], ["systemctl", "is-system-running"])


class ApplierTests(TuyaTestCase):
    def apply(self, colors=None):
        with mock.patch.object(tuya_applier.subprocess, "Popen") as popen:
            tuya_applier.apply(str(self.dir), colors or {"accent": "#aabbcc"})
        return popen

    def test_noop_without_config(self):
        self.assertFalse(self.apply().called)

    def test_noop_when_sync_off_or_no_light(self):
        self.write_config([light()], sync_theme=False)
        self.assertFalse(self.apply().called)
        self.write_config([vacuum()])
        self.assertFalse(self.apply().called)

    def test_noop_on_broken_config(self):
        self.cfg.parent.mkdir(parents=True)
        self.cfg.write_text("{nope", encoding="utf-8")
        self.assertFalse(self.apply().called)

    def test_spawns_helper_detached(self):
        self.write_config([light()])
        popen = self.apply({"accent": "#ffaabbcc"})
        popen.assert_called_once()
        args, kwargs = popen.call_args
        self.assertEqual(args[0][0], sys.executable)
        self.assertEqual(Path(args[0][1]).resolve(), SCRIPTS_DIR / "tuya" / "mixtap3_tuya.py")
        self.assertEqual(args[0][2:], ["sync-theme", "--color", "#aabbcc", "--latest"])
        self.assertEqual(self.sync_color.read_text().strip(), "#aabbcc")
        self.assertTrue(kwargs["start_new_session"])
        self.assertEqual(kwargs["stdout"], tuya_applier.subprocess.DEVNULL)

    def test_latest_colour_is_stored_before_each_spawn(self):
        self.write_config([light()])
        self.apply({"accent": "#111111"})
        self.apply({"accent": "#222222"})
        self.assertEqual(self.sync_color.read_text().strip(), "#222222")
        self.assertEqual([p.name for p in self.sync_color.parent.iterdir()],
                         ["tuya_sync_color"])

    def test_spawns_even_if_state_file_cannot_be_written(self):
        self.write_config([light()])
        with mock.patch.object(tuya_applier, "_store_color", side_effect=OSError):
            popen = self.apply()
        popen.assert_called_once()

    def test_swallows_popen_errors(self):
        self.write_config([light()])
        with mock.patch.object(tuya_applier.subprocess, "Popen", side_effect=OSError):
            tuya_applier.apply(str(self.dir), {"accent": "#aabbcc"})

    def test_custom_mode_does_not_push_the_accent(self):
        self.write_config([light()], sync_mode="custom", custom_color="#102030")
        self.assertFalse(self.apply().called)
        self.assertFalse(self.sync_color.exists())

    def test_complementary_mode_pushes_the_complement(self):
        self.write_config([light()], sync_mode="complementary")
        popen = self.apply({"accent": "#aabbcc", "accentComplementary": "#112233"})
        args, _ = popen.call_args
        self.assertEqual(args[0][2:], ["sync-theme", "--color", "#112233", "--latest"])

    def test_complementary_mode_without_key_is_a_noop(self):
        self.write_config([light()], sync_mode="complementary")
        self.assertFalse(self.apply({"accent": "#aabbcc"}).called)

    def test_registered(self):
        import apply_theme

        self.assertIs(apply_theme.APPLIERS["tuya"], tuya_applier.apply)


if __name__ == "__main__":
    unittest.main()
