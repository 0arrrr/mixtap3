#!/usr/bin/env python3
"""Mixtap3 hardware control helper: fans (CoolerControl) and RGB (OpenRGB).

Fans are controlled through the CoolerControl daemon REST API
(http://localhost:11987 by default): the daemon runs as root, so no
passwordless sudoers rule is needed here, and it persists settings
across reboots on its own. Any hwmon fan (motherboard SuperIO, GPU)
and any liquidctl USB device the daemon sees shows up as a channel.

RGB is controlled through the `openrgb` CLI. Motherboard SMBus devices
need the user to be in the `i2c` group (the installer handles that);
USB devices come from the udev rules shipped with the openrgb package.

Subcommands (all print one JSON object to stdout):

    status                                  Full state for the panel
    fan-set <device_uid> <channel> <pct>    Set a fan to a fixed %
    fan-auto <device_uid> <channel>         Reset a fan to hardware default
    rgb-set [--device INDEX|NAME] [--mode MODE] [--color RRGGBB]
    apply                                   Re-apply the saved RGB state

Environment:
    MIXTAP3_CC_URL        CoolerControl base URL (default localhost:11987)
    MIXTAP3_CC_PASSWORD   CoolerControl admin password (default "coolAdmin",
                          the daemon's factory default; change it in the
                          CoolerControl UI if you set Access Protection).
"""

import argparse
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

CC_BASE = os.environ.get("MIXTAP3_CC_URL", "http://localhost:11987").rstrip("/")
CC_PASSWORD = os.environ.get("MIXTAP3_CC_PASSWORD", "coolAdmin")
CC_TIMEOUT = 10

STATE_PATH = Path.home() / ".config" / "mixtap3" / "hwcontrol.json"


# ---------------------------------------------------------------------------
# CoolerControl daemon client
# ---------------------------------------------------------------------------


class CoolerControl:
    def __init__(self, base=CC_BASE, password=CC_PASSWORD):
        self.base = base.rstrip("/")
        self.password = password
        jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(jar)
        )
        self._logged_in = False

    def _request(self, method, path, body=None):
        data = None
        headers = {"Accept": "application/json"}
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers
        )
        try:
            with self.opener.open(req, timeout=CC_TIMEOUT) as resp:
                raw = resp.read().decode()
        except urllib.error.HTTPError as error:
            if error.code == 401 and not self._logged_in:
                self.login()
                return self._request(method, path, body)
            raise
        return json.loads(raw) if raw.strip() else {}

    def login(self):
        import base64

        token = base64.b64encode(f"CCAdmin:{self.password}".encode()).decode()
        req = urllib.request.Request(
            self.base + "/login",
            data=b"",
            method="POST",
            headers={"Authorization": f"Basic {token}"},
        )
        with self.opener.open(req, timeout=CC_TIMEOUT) as resp:
            resp.read()
        self._logged_in = True

    def devices(self):
        return self._request("GET", "/devices").get("devices", [])

    def status(self):
        return self._request("GET", "/status").get("devices", [])

    def settings(self, device_uid):
        return self._request("GET", f"/devices/{device_uid}/settings").get(
            "settings", []
        )

    def set_manual(self, device_uid, channel, pct):
        pct = max(0, min(100, int(pct)))
        self._request(
            "PUT",
            f"/devices/{device_uid}/settings/{channel}/manual",
            {"speed_fixed": pct},
        )

    def reset(self, device_uid, channel):
        self._request("PUT", f"/devices/{device_uid}/settings/{channel}/reset")


# ---------------------------------------------------------------------------
# Pure parsing/merging helpers (unit-tested in tests/test_hwcontrol.py)
# ---------------------------------------------------------------------------


def merge_fan_status(devices, statuses, settings_by_uid):
    """Merge /devices + /status + per-device settings into fan rows.

    A channel counts as a fan when it carries speed_options. The latest
    status_history entry wins for rpm/duty readings.
    """
    status_by_uid = {entry.get("uid"): entry for entry in statuses or []}
    fans = []
    for device in devices or []:
        uid = device.get("uid", "")
        channels = (device.get("info") or {}).get("channels") or {}
        latest = {}
        history = (status_by_uid.get(uid) or {}).get("status_history") or []
        if history:
            for channel_status in history[-1].get("channels") or []:
                latest[channel_status.get("name")] = channel_status
        settings = {
            entry.get("channel_name"): entry
            for entry in settings_by_uid.get(uid, [])
        }
        for channel_name, info in channels.items():
            options = info.get("speed_options")
            if not options:
                continue
            reading = latest.get(channel_name) or {}
            setting = settings.get(channel_name) or {}
            if "speed_fixed" in setting:
                mode, speed_fixed = "manual", setting.get("speed_fixed")
            elif "profile_uid" in setting:
                mode, speed_fixed = "profile", None
            else:
                mode, speed_fixed = "default", None
            fans.append(
                {
                    "device_uid": uid,
                    "device_name": device.get("name", ""),
                    "channel": channel_name,
                    "label": info.get("label") or channel_name,
                    "controllable": bool(options.get("fixed_enabled")),
                    "mode": mode,
                    "speed_fixed": speed_fixed,
                    "rpm": reading.get("rpm"),
                    "duty": reading.get("duty"),
                }
            )
    return fans


# QuoteIfNecessary() in OpenRGB's cli.cpp wraps names containing spaces
# in single quotes: 'Spectrum Cycle'. The active mode is bracketed
# around that: ['Spectrum Cycle'].
_TOKEN_RE = re.compile(
    r'\["([^"]+)"\]|\[\'([^\']+)\'\]|\[(\S+)\]|"([^"]+)"|\'([^\']+)\'|(\S+)'
)


def _tokens(text):
    # Groups 1-3 are the bracketed (active) forms, 4-6 plain/quoted/bare.
    tokens = []
    for match in _TOKEN_RE.finditer(text):
        for index, is_active in (
            (1, True),
            (2, True),
            (3, True),
            (4, False),
            (5, False),
            (6, False),
        ):
            value = match.group(index)
            if value is not None:
                tokens.append((value, is_active))
                break
    return tokens


def parse_openrgb_list(text):
    """Parse `openrgb --list-detailed` output into device dicts.

    Format per device (see cli.cpp OptionListDevices):
        0: Device Name
          Type:           Motherboard
          Modes:          static [rainbow] "Wave"
          Zones:          ...
          LEDs:           ...

    The active mode is wrapped in brackets.
    """
    devices = []
    current = None
    for line in (text or "").splitlines():
        header = re.match(r"^(\d+):\s+(.+?)\s*$", line)
        if header:
            current = {
                "index": int(header.group(1)),
                "name": header.group(2),
                "type": "",
                "modes": [],
                "active_mode": "",
                "zones": [],
            }
            devices.append(current)
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped.startswith("Type:"):
            current["type"] = stripped.split(":", 1)[1].strip()
        elif stripped.startswith("Modes:"):
            body = stripped.split(":", 1)[1]
            tokens = _tokens(body)
            current["modes"] = [value for value, _ in tokens]
            current["active_mode"] = next(
                (value for value, active in tokens if active), ""
            )
        elif stripped.startswith("Zones:"):
            body = stripped.split(":", 1)[1]
            current["zones"] = [value for value, _ in _tokens(body)]
    return devices


_HEX_RE = re.compile(r"^[0-9a-fA-F]{6}$")


def valid_color(value):
    return bool(_HEX_RE.match(value or ""))


# ---------------------------------------------------------------------------
# State (saved RGB choices, re-applied at login by the user service)
# ---------------------------------------------------------------------------


def load_state():
    try:
        return json.loads(STATE_PATH.read_text())
    except (OSError, ValueError):
        return {}


def save_state(state):
    try:
        STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        STATE_PATH.write_text(json.dumps(state, indent=2) + "\n")
    except OSError:
        pass


# A plain `openrgb` invocation re-detects every device from scratch,
# which takes ~20 s on this machine (iCUE Link / SMBus / USB probing).
# With the SDK server running, the same command autoconnects to it and
# answers in milliseconds. Keep the server up (the installer installs
# a user service for it; ensure_server() also starts one on demand).
OPENRGB_PORT = 6742


def _server_listening():
    import socket

    try:
        with socket.create_connection(("127.0.0.1", OPENRGB_PORT), timeout=0.3):
            return True
    except OSError:
        return False


def _device_count():
    proc = subprocess.run(
        ["openrgb", "--list-detailed"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    return len(parse_openrgb_list(proc.stdout))


def _wait_devices_settled(timeout=90):
    """Wait until the server's device enumeration stops growing.

    The listening socket opens before detection finishes, so a list
    taken too early can miss devices (and shift indices). Poll until
    the count is stable across two consecutive checks.
    """
    import time

    deadline = time.monotonic() + timeout
    previous = -1
    stable_polls = 0
    while time.monotonic() < deadline:
        if not _server_listening():
            time.sleep(0.5)
            continue
        try:
            count = _device_count()
        except Exception:
            count = -1
        if count > 0 and count == previous:
            stable_polls += 1
            if stable_polls >= 2:
                return True
        else:
            stable_polls = 0
        previous = count
        time.sleep(1)
    return False


def ensure_server(settle=False):
    """Make sure the OpenRGB SDK server is running; start it if needed."""
    if _server_listening():
        if settle:
            _wait_devices_settled()
        return True
    try:
        subprocess.Popen(
            ["openrgb", "--server"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError:
        return False
    import time

    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        if _server_listening():
            if settle:
                _wait_devices_settled()
            return True
        time.sleep(0.5)
    return False


def rgb_devices():
    ensure_server()
    proc = subprocess.run(
        ["openrgb", "--list-detailed"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    return parse_openrgb_list(proc.stdout)


def run_openrgb(args):
    ensure_server()
    proc = subprocess.run(
        ["openrgb", *args], capture_output=True, text=True, timeout=120
    )
    output = (proc.stdout + proc.stderr).strip()
    if proc.returncode == 0:
        return True, output
    # OpenRGB can segfault (139/SIGSEGV) during shutdown after having
    # already applied the change — observed with ENE DRAM devices.
    # Treat that as success unless it printed an actual error.
    crashed_after_apply = proc.returncode in (139, -11) and "Error:" not in output
    return crashed_after_apply, output


def rgb_apply(device_key, mode, color):
    args = []
    if device_key not in (None, "", "all"):
        args += ["--device", str(device_key)]
    if mode:
        args += ["--mode", mode]
    if color:
        args += ["--color", color]
    if not mode and not color:
        return False, "nothing to apply (need a mode and/or a color)"
    return run_openrgb(args)


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_status(_args):
    result = {
        "coolercontrol": {"available": False, "error": ""},
        "fans": [],
        "rgb": {"available": False, "devices": []},
        "rgb_state": load_state().get("rgb", {}),
    }
    try:
        client = CoolerControl()
        devices = client.devices()
        statuses = client.status()
        settings_by_uid = {}
        for device in devices:
            uid = device.get("uid", "")
            try:
                settings_by_uid[uid] = client.settings(uid)
            except Exception:
                settings_by_uid[uid] = []
        result["fans"] = merge_fan_status(devices, statuses, settings_by_uid)
        result["coolercontrol"]["available"] = True
    except Exception as error:  # daemon down is a normal state, not a crash
        result["coolercontrol"]["error"] = str(error)
    try:
        result["rgb"]["devices"] = rgb_devices()
        result["rgb"]["available"] = True
    except Exception as error:
        result["rgb"]["error"] = str(error)
    print(json.dumps(result, separators=(",", ":")))
    return 0


def cmd_fan_set(args):
    client = CoolerControl()
    client.set_manual(args.device_uid, args.channel, args.percent)
    print(json.dumps({"ok": True}))
    return 0


def cmd_fan_auto(args):
    client = CoolerControl()
    client.reset(args.device_uid, args.channel)
    print(json.dumps({"ok": True}))
    return 0


def cmd_rgb_set(args):
    color = args.color.lstrip("#") if args.color else ""
    if color and not valid_color(color):
        print(json.dumps({"ok": False, "error": f"invalid color: {args.color}"}))
        return 1
    mode = args.mode
    if color and not mode and args.device not in (None, "", "all"):
        # A colour picked while the device is Off/Direct changes nothing
        # visible; fall back to Static so the click does what it looks like.
        try:
            for device in rgb_devices():
                if str(device["index"]) == str(args.device) or device["name"] == args.device:
                    if device["active_mode"] in ("", "Off", "Direct"):
                        mode = "Static"
                    break
        except Exception:
            pass
    ok, output = rgb_apply(args.device, mode, color)
    if ok:
        state = load_state()
        entries = state.setdefault("rgb", {})
        key = str(args.device) if args.device not in (None, "") else "all"
        entry = entries.setdefault(key, {})
        if mode:
            entry["mode"] = mode
        if color:
            entry["color"] = color
        save_state(state)
    print(json.dumps({"ok": ok, "error": "" if ok else output[-500:]}))
    return 0 if ok else 1


def cmd_apply(_args):
    # Runs at login, possibly while the server is still enumerating.
    # Registration can reset a device to Off after an early apply, so
    # re-apply until the active modes match the saved ones (or give up
    # after ~2 minutes; the next login retries).
    import time

    ensure_server(settle=True)
    entries = load_state().get("rgb", {})
    applied = 0
    deadline = time.monotonic() + 120
    while True:
        pending = []
        for key, entry in entries.items():
            device = None if key == "all" else key
            ok, _output = rgb_apply(device, entry.get("mode"), entry.get("color"))
            applied += 1 if ok else 0
            if entry.get("mode"):
                pending.append((key, entry["mode"]))
        if not pending:
            break
        time.sleep(2)
        try:
            current = {
                str(device["index"]): device["active_mode"] for device in rgb_devices()
            }
        except Exception:
            current = {}
        mismatched = [
            key
            for key, mode in pending
            if key != "all" and current.get(key) not in (mode, "")
        ]
        if not mismatched or time.monotonic() > deadline:
            break
        entries = {key: entries[key] for key in mismatched}
    print(json.dumps({"ok": True, "applied": applied}))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status")
    sub.add_parser("apply")

    fan_set = sub.add_parser("fan-set")
    fan_set.add_argument("device_uid")
    fan_set.add_argument("channel")
    fan_set.add_argument("percent", type=int)

    fan_auto = sub.add_parser("fan-auto")
    fan_auto.add_argument("device_uid")
    fan_auto.add_argument("channel")

    rgb_set = sub.add_parser("rgb-set")
    rgb_set.add_argument("--device", default="")
    rgb_set.add_argument("--mode", default="")
    rgb_set.add_argument("--color", default="")

    args = parser.parse_args(argv)
    handlers = {
        "status": cmd_status,
        "apply": cmd_apply,
        "fan-set": cmd_fan_set,
        "fan-auto": cmd_fan_auto,
        "rgb-set": cmd_rgb_set,
    }
    try:
        return handlers[args.command](args)
    except Exception as error:
        print(json.dumps({"ok": False, "error": str(error)}))
        return 1


if __name__ == "__main__":
    sys.exit(main())
