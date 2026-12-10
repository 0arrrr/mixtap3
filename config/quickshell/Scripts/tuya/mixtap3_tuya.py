#!/usr/bin/env python3
"""Control Tuya wifi lights and robot vacuums locally through tinytuya.

Every command prints exactly one JSON object on stdout. Failures print
{"ok": false, "error": "..."} and exit with status 1.

Configuration lives in ~/.config/mixtap3/tuya.json (override with the
MIXTAP3_TUYA_CONFIG environment variable) and holds the local device keys, so
it is written atomically with mode 0600.
"""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True

CONFIG_VERSION = 1
CONNECTION_TIMEOUT = 3
CONNECTION_RETRY_LIMIT = 1
STATUS_DEADLINE = 4.5  # seconds to wait for all devices in `status`
COMMAND_DEADLINE = 8.0  # seconds to wait for all devices in other commands
CONFIG_LOCK_TIMEOUT = 5.0  # seconds to wait to read-modify-write tuya.json
DISCOVER_SCANTIME = 2.5  # seconds a LAN scan for one device may take
SYNC_LOCK_TIMEOUT = 20.0  # seconds a theme sync waits for the previous one
SHUTDOWN_DEADLINE = 8.0  # seconds the shutdown hook waits for the lights
SETTLE_SECONDS = 0.5  # vacuums report the new state a moment after a command
NOT_FOUND_MESSAGE = "Not found on the local network (is it on the same Wi-Fi?)"

LIGHT_CATEGORIES = {"dj", "dd", "fwd", "dc", "xdd", "tgq"}
VACUUM_CATEGORIES = {"sd"}

SYNC_MODES = ("wallpaper", "complementary", "custom")
DEFAULT_CUSTOM_COLOR = "#ff6a00"
# Jobs that mean the machine is going down (not just a service restart).
SHUTDOWN_TARGETS = (
    "poweroff.target",
    "reboot.target",
    "halt.target",
    "kexec.target",
    "shutdown.target",
)

DEFAULT_VACUUM_DPS = {
    "power_go": "2",
    "mode": "3",
    "status": "5",
    "battery": "6",
    "suction": "9",
    "pause": None,
    "charge": None,
}

# Tuya function code(s) -> our dps key, first match wins.
VACUUM_CODES = {
    "power_go": ("power_go", "switch_go"),
    "mode": ("mode",),
    "status": ("status",),
    "battery": ("electricity_left", "battery_percentage"),
    "suction": ("suction",),
    "pause": ("pause",),
    "charge": ("switch_charge",),
}

CLEANING_STATUSES = {
    "smart", "cleaning", "clean", "zone_clean", "pose_clean", "part_clean",
    "select_room", "selectroom", "goto_pos", "spot", "spot_clean", "random",
    "sweep", "mop", "auto",
}


class TuyaError(Exception):
    """A failure with a message that is safe to show to the user."""


def _tinytuya():
    try:
        import tinytuya  # noqa: PLC0415 - lazy on purpose
    except Exception as exc:
        raise TuyaError("tinytuya is not installed (install python-tinytuya)") from exc
    return tinytuya


def tinytuya_installed():
    try:
        _tinytuya()
    except TuyaError:
        return False
    return True


# ---------------------------------------------------------------- config


def config_path():
    override = os.environ.get("MIXTAP3_TUYA_CONFIG")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(os.path.expanduser("~"), ".config", "mixtap3", "tuya.json")


def _as_version(value, default=3.3):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _normalize_device(raw):
    if not isinstance(raw, dict):
        return None
    dev_id = str(raw.get("id") or "").strip()
    key = str(raw.get("key") or "").strip()
    dev_type = raw.get("type")
    if not dev_id or dev_type not in ("light", "vacuum"):
        return None
    ip = str(raw.get("ip") or "").strip()
    device = {
        "name": str(raw.get("name") or dev_id),
        "type": dev_type,
        "id": dev_id,
        "key": key,
        "ip": ip if ip and ip.lower() != "auto" else "Auto",
        "version": _as_version(raw.get("version")),
    }
    if dev_type == "vacuum":
        dps = dict(DEFAULT_VACUUM_DPS)
        given = raw.get("dps")
        if isinstance(given, dict):
            for name in DEFAULT_VACUUM_DPS:
                if name in given:
                    value = given[name]
                    dps[name] = None if value is None else str(value)
        device["dps"] = dps
    return device


def load_config(path=None):
    """Return the normalized config; a missing file is an empty config."""
    path = path or config_path()
    config = {
        "version": CONFIG_VERSION,
        "sync_theme": False,
        "sync_mode": "wallpaper",
        "custom_color": DEFAULT_CUSTOM_COLOR,
        "off_on_shutdown": True,
        "devices": [],
    }
    if not os.path.exists(path):
        return config
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise TuyaError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise TuyaError(f"{path} is not a JSON object")
    config["sync_theme"] = bool(data.get("sync_theme", False))
    mode = data.get("sync_mode")
    if mode in SYNC_MODES:
        config["sync_mode"] = mode
    try:
        config["custom_color"] = to_hex(*parse_hex(data.get("custom_color")))
    except TuyaError:
        pass
    config["off_on_shutdown"] = bool(data.get("off_on_shutdown", True))
    devices = data.get("devices")
    if isinstance(devices, list):
        config["devices"] = [d for d in map(_normalize_device, devices) if d]
    return config


def save_config(config, path=None):
    """Write the config atomically with mode 0600."""
    path = path or config_path()
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tuya-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except Exception as exc:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        if isinstance(exc, OSError):
            raise TuyaError(f"Cannot write {path}: {exc}") from exc
        raise


# ---------------------------------------------------------------- colours


def parse_hex(value):
    text = str(value or "").strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{3}", text):
        text = "".join(c * 2 for c in text)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        raise TuyaError(f"Invalid colour '{value}' (expected #rrggbb)")
    return int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16)


def to_hex(r, g, b):
    clamp = lambda v: max(0, min(255, int(round(v))))  # noqa: E731
    return "#{:02x}{:02x}{:02x}".format(clamp(r), clamp(g), clamp(b))


def parse_percent(value, label="value"):
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise TuyaError(f"Invalid {label} '{value}' (expected 0-100)") from None
    return max(0, min(100, int(round(number))))


# ---------------------------------------------------------------- devices


def _error_text(response):
    """Return the error message of a tinytuya response, or None."""
    if isinstance(response, dict):
        error = response.get("Error") or response.get("error")
        if error:
            return str(error)
    return None


def _is_auto(device):
    return str(device.get("ip") or "Auto").strip().lower() == "auto"


def _valid_ip(ip):
    return (
        isinstance(ip, str)
        and bool(ip.strip())
        and ip.strip().lower() != "auto"
        and ip.strip() != "0.0.0.0"
    )


def _valid_version(value):
    try:
        return float(value) > 0
    except (TypeError, ValueError):
        return False


# LAN address and protocol version found while talking to devices, saved to the
# config once the worker threads are done (see _persist_discoveries).
_DISCOVERED = {}
_DISCOVERED_LOCK = threading.Lock()


def _record_discovery(dev_id, ip, version):
    """Remember ip/version for later; never guesses a missing version."""
    if _valid_ip(ip) and _valid_version(version):
        with _DISCOVERED_LOCK:
            _DISCOVERED[dev_id] = (ip.strip(), float(version))


def _note_success(device, handle, result):
    """After a good answer from an "Auto" device, remember where it lives."""
    if _is_auto(device) and isinstance(result, dict) and result.get("online", True):
        _record_discovery(
            device["id"], getattr(handle, "address", None), getattr(handle, "version", None)
        )


def _persist_discoveries():
    """Cache the discovered ip/version in the config; never raises."""
    with _DISCOVERED_LOCK:
        found = dict(_DISCOVERED)
        _DISCOVERED.clear()
    if not found:
        return
    try:
        path = config_path()
        with _ConfigLock():
            config = load_config(path)
            changed = False
            for device in config["devices"]:
                new = found.get(device["id"])
                if new and (device["ip"], device["version"]) != new:
                    device["ip"], device["version"] = new
                    changed = True
            if changed:
                save_config(config, path)
    except Exception:
        pass  # a cache that cannot be written must not fail the command


def _scan(tt, dev_id):
    """Find one device on the LAN with a bounded scan (tinytuya's own default is 18 s)."""
    scanner = getattr(tt, "scanner", None)
    if scanner is not None and hasattr(scanner, "devices"):
        found = scanner.devices(
            verbose=False,
            poll=False,
            forcescan=False,
            byID=True,
            wantids=(dev_id,),
            scantime=DISCOVER_SCANTIME,
        )
        info = found.get(dev_id) if isinstance(found, dict) else None
        return info if isinstance(info, dict) else {}
    return tt.find_device(dev_id)


def _discover(device):
    """Look the device up on the LAN; (ip, version) or None."""
    try:
        info = _scan(_tinytuya(), device["id"])
    except Exception:
        return None
    ip = info.get("ip") if isinstance(info, dict) else None
    if not _valid_ip(ip) or not _valid_version(info.get("version")):
        return None
    return ip.strip(), float(info["version"])


# Failures where the device was never reached, so retrying elsewhere is safe.
CONNECT_FAILURES = (
    "unable to connect",
    "unreachable",
    "connection refused",
    "no route to host",
    "not found on the local network",
)


def _connect_failure(failure):
    """True for "could not reach the device"; False for key, version or data errors."""
    if isinstance(failure, TuyaError) or isinstance(failure, str):
        text = str(failure).lower()
        return any(marker in text for marker in CONNECT_FAILURES)
    if isinstance(failure, (RuntimeError, ConnectionError, TimeoutError, OSError)):
        return True
    return False


def _heal(device, run):
    """Run run(device); when a fixed address fails, rediscover it once and retry."""
    if _is_auto(device):
        return run(device)
    error = result = None
    try:
        result = run(device)
        if not isinstance(result, dict) or result.get("online", True):
            return result
        failure = result.get("error", "")
    except Exception as exc:
        error = failure = exc
    if not _connect_failure(failure):
        if error is not None:
            raise error
        return result
    found = _discover(device)
    if found is None or found == (device["ip"], _as_version(device.get("version"), 0)):
        if error is not None:
            raise error
        return result
    healed = dict(device, ip=found[0], version=found[1])
    retry = run(healed)
    if not isinstance(retry, dict) or retry.get("online", True):
        _record_discovery(device["id"], found[0], found[1])
    return retry


def _open(device, persist=False):
    """Create a device handle; persist keeps one socket for the whole command."""
    tt = _tinytuya()
    cls = tt.BulbDevice if device["type"] == "light" else tt.Device
    try:
        handle = cls(
            device["id"],
            address=device.get("ip") or "Auto",
            local_key=device.get("key", ""),
            version=device.get("version", 3.3),
            connection_timeout=CONNECTION_TIMEOUT,
            connection_retry_limit=CONNECTION_RETRY_LIMIT,
            persist=persist,
        )
    except RuntimeError as exc:
        if _is_auto(device):
            raise TuyaError(NOT_FOUND_MESSAGE) from exc
        raise
    return handle


def _close(handle):
    try:
        handle.close()
    except Exception:
        pass


def _offline(device, message):
    return {
        "name": device["name"],
        "type": device["type"],
        "online": False,
        "error": str(message),
    }


def _light_status(device, handle):
    try:
        state = handle.state()
    except RuntimeError:
        # tinytuya raises this when the first status request got no answer.
        return _offline(device, "Device unreachable (check IP, key and version)")
    message = _error_text(state)
    if message:
        return _offline(device, message)
    mode = str(state.get("mode") or "white").lower()
    if mode.startswith("scene"):
        mode = "scene"
    elif mode not in ("white", "colour", "scene", "music"):
        mode = "white"
    try:
        brightness = parse_percent(handle.get_brightness_percentage(state=state))
    except Exception:
        brightness = 0
    color = "#000000"
    try:
        rgb = handle.colour_rgb(state=state)
        if isinstance(rgb, (tuple, list)) and len(rgb) >= 3:
            color = to_hex(*rgb[:3])
    except Exception:
        pass
    on = state.get("is_on", state.get("switch"))
    return {
        "name": device["name"],
        "type": "light",
        "online": True,
        "on": bool(on),
        "mode": mode,
        "brightness": brightness,
        "color": color,
    }


def _vacuum_status(device, handle):
    response = handle.status()
    message = _error_text(response)
    if message:
        return _offline(device, message)
    dps = response.get("dps") if isinstance(response, dict) else None
    if not isinstance(dps, dict):
        return _offline(device, "no data points in the response")
    mapping = device["dps"]

    def read(name):
        dp = mapping.get(name)
        return dps.get(str(dp)) if dp is not None else None

    raw_status = read("status")
    status = None if raw_status is None else str(raw_status)
    if status is not None:
        lowered = status.lower()
        cleaning = lowered in CLEANING_STATUSES or "clean" in lowered
    else:
        cleaning = bool(read("power_go"))
    battery = read("battery")
    try:
        battery = parse_percent(battery) if battery is not None else None
    except TuyaError:
        battery = None
    suction = read("suction")
    return {
        "name": device["name"],
        "type": "vacuum",
        "online": True,
        "status": status or "",
        "cleaning": cleaning,
        "battery": battery,
        "suction": None if suction is None else str(suction),
    }


def device_status(device, handle=None):
    own = handle is None
    try:
        if own:
            handle = _open(device)
        if device["type"] == "light":
            result = _light_status(device, handle)
        else:
            result = _vacuum_status(device, handle)
        if own:
            _note_success(device, handle, result)
        return result
    except TuyaError:
        raise
    except Exception as exc:
        return _offline(device, exc)
    finally:
        if own and handle is not None:
            _close(handle)


def _set_value(handle, dp, value):
    result = handle.set_value(dp, value)
    message = _error_text(result)
    if message:
        raise TuyaError(message)


def _check(result):
    message = _error_text(result)
    if message:
        raise TuyaError(message)
    return result


def run_light_action(device, handle, action, value=None, temp=None, brightness=None):
    if action == "toggle":
        state = handle.state()
        message = _error_text(state)
        if message:
            raise TuyaError(message)
        action = "off" if state.get("is_on", state.get("switch")) else "on"
    if action == "on":
        _check(handle.turn_on())
    elif action == "off":
        _check(handle.turn_off())
    elif action == "brightness":
        pct = parse_percent(value, "brightness")
        _check(handle.turn_on())
        _check(handle.set_brightness_percentage(pct))
    elif action == "color":
        r, g, b = parse_hex(value)
        _check(handle.turn_on())
        _check(handle.set_colour(r, g, b))
    elif action == "white":
        _check(handle.turn_on())
        _check(
            handle.set_white_percentage(
                parse_percent(100 if brightness is None else brightness, "brightness"),
                parse_percent(50 if temp is None else temp, "temperature"),
            )
        )
    else:
        raise TuyaError(f"Unknown light action '{action}'")


def run_vacuum_action(device, handle, action, value=None):
    dps = device["dps"]

    def need(name):
        if dps.get(name) is None:
            raise TuyaError(f"'{name}' is not mapped for {device['name']}")
        return dps[name]

    if action == "start":
        _set_value(handle, need("power_go"), True)
    elif action == "pause":
        if dps.get("pause") is not None:
            _set_value(handle, dps["pause"], True)
        else:
            _set_value(handle, need("power_go"), False)
    elif action == "dock":
        if dps.get("charge") is not None:
            _set_value(handle, dps["charge"], True)
        else:
            _set_value(handle, need("mode"), "chargego")
    elif action == "suction":
        if value is None or str(value).strip() == "":
            raise TuyaError("suction needs a level")
        _set_value(handle, need("suction"), str(value))
    else:
        raise TuyaError(f"Unknown vacuum action '{action}'")


def _in_threads(items, worker, deadline):
    """Run worker(item) for every item in a thread; results keep item order."""
    results = [None] * len(items)

    def target(index, item):
        try:
            results[index] = worker(item)
        except TuyaError as exc:
            results[index] = _offline(item, exc)
        except Exception as exc:  # never let one device break the rest
            results[index] = _offline(item, exc)

    threads = []
    for index, item in enumerate(items):
        thread = threading.Thread(target=target, args=(index, item), daemon=True)
        thread.start()
        threads.append(thread)
    end = time.monotonic() + deadline
    for thread in threads:
        thread.join(max(0.0, end - time.monotonic()))
    for index, item in enumerate(items):
        if results[index] is None:
            results[index] = _offline(
                item, NOT_FOUND_MESSAGE if _is_auto(item) else "timed out"
            )
    return results


# ---------------------------------------------------------------- commands


def cmd_status(args):
    path = config_path()
    config = load_config(path)
    installed = tinytuya_installed()
    devices = config["devices"]
    if installed:
        # Healthy devices answer in well under a second; only an uncached
        # ("Auto") or stale address needs a LAN scan and a retry, so wait
        # the long deadline (still under the 10 s the shell polls at).
        statuses = _in_threads(
            devices, lambda d: _heal(d, device_status), COMMAND_DEADLINE
        )
        _persist_discoveries()
    else:
        statuses = [_offline(d, "tinytuya is not installed") for d in devices]
    return {
        "ok": True,
        "installed": installed,
        "configured": bool(devices),
        "config_path": path,
        "sync_theme": config["sync_theme"],
        "sync_mode": config["sync_mode"],
        "custom_color": config["custom_color"],
        "off_on_shutdown": config["off_on_shutdown"],
        "devices": statuses,
    }


def _select(config, kind, name):
    devices = [d for d in config["devices"] if d["type"] == kind]
    if name is not None:
        devices = [d for d in devices if d["name"].lower() == name.lower()]
        if not devices:
            raise TuyaError(f"No {kind} named '{name}'")
    if not devices:
        raise TuyaError(f"No {kind} configured (run: mixtap3_tuya.py import PATH)")
    return devices


def _command_result(results):
    if all(not r.get("online", False) for r in results):
        first = next((r.get("error") for r in results if r.get("error")), "offline")
        return {"ok": False, "error": str(first), "devices": results}
    return {"ok": True, "devices": results}


def cmd_light(args):
    _tinytuya()
    config = load_config()
    devices = _select(config, "light", args.device)
    value = args.value
    if args.action in ("brightness", "color") and value is None:
        raise TuyaError(f"{args.action} needs a value")
    if args.action == "color":
        parse_hex(value)
    if args.action == "brightness":
        parse_percent(value, "brightness")

    def attempt(device):
        handle = _open(device, persist=True)
        try:
            run_light_action(
                device, handle, args.action, value, args.temp, args.brightness
            )
            result = _light_status(device, handle)
            _note_success(device, handle, result)
            return result
        finally:
            _close(handle)

    results = _in_threads(devices, lambda d: _heal(d, attempt), COMMAND_DEADLINE)
    _persist_discoveries()
    return _command_result(results)


def cmd_vacuum(args):
    _tinytuya()
    config = load_config()
    devices = _select(config, "vacuum", args.device)

    def attempt(device):
        handle = _open(device, persist=True)
        try:
            run_vacuum_action(device, handle, args.action, args.value)
            if SETTLE_SECONDS:
                time.sleep(SETTLE_SECONDS)
            result = _vacuum_status(device, handle)
            _note_success(device, handle, result)
            return result
        finally:
            _close(handle)

    results = _in_threads(devices, lambda d: _heal(d, attempt), COMMAND_DEADLINE)
    _persist_discoveries()
    return _command_result(results)


def sync_color_path():
    """File that holds the colour the lights should have (written by the applier)."""
    override = os.environ.get("MIXTAP3_TUYA_SYNC_COLOR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(
        os.path.expanduser("~"), ".cache", "mixtap3", "tuya_sync_color"
    )


def _read_color(path):
    """Return a normalized #rrggbb from a state file, or None."""
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read().strip()
        return to_hex(*parse_hex(text))
    except (OSError, ValueError, TuyaError):
        return None


def _write_text_atomic(path, text):
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tuya-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


class _SyncLock:
    """Exclusive lock so only one theme sync talks to the bulbs at a time."""

    message = "Timed out waiting for another theme sync"

    def __init__(self, path, timeout):
        self.path = path
        self.timeout = timeout
        self.fd = None

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        end = time.monotonic() + self.timeout
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() >= end:
                    os.close(self.fd)
                    self.fd = None
                    raise TuyaError(self.message) from None
                time.sleep(0.1)

    def __exit__(self, *exc):
        if self.fd is not None:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_UN)
            finally:
                os.close(self.fd)
                self.fd = None
        return False


class _ConfigLock(_SyncLock):
    """Serializes every load-modify-save of tuya.json."""

    message = "Timed out waiting for another change to the Tuya config"

    def __init__(self, timeout=CONFIG_LOCK_TIMEOUT):
        super().__init__(config_path() + ".lock", timeout)


def cmd_sync_theme(args):
    parse_hex(args.color)
    config = load_config()
    lights = [d for d in config["devices"] if d["type"] == "light"]
    if not lights:
        return {"ok": True, "synced": [], "skipped": []}
    if not (config["sync_theme"] or args.force):
        return {"ok": True, "synced": [], "skipped": [d["name"] for d in lights]}
    _tinytuya()

    state_path = sync_color_path()
    applied_path = state_path + ".applied"
    with _SyncLock(state_path + ".lock", SYNC_LOCK_TIMEOUT):
        if args.latest:
            # The applier stores the newest colour before it spawns a helper,
            # so a helper that waited for the lock applies the latest one.
            color = _read_color(state_path) or to_hex(*parse_hex(args.color))
            if _read_color(applied_path) == color:
                return {"ok": True, "synced": [], "skipped": [], "already_applied": True}
        else:
            color = to_hex(*parse_hex(args.color))
        r, g, b = parse_hex(color)

        def worker(device):
            handle = _open(device, persist=True)
            try:
                state = handle.state()
                if _error_text(state) or not state.get("is_on", state.get("switch")):
                    return {"name": device["name"], "synced": False}
                _check(handle.set_colour(r, g, b))
                _note_success(device, handle, {"online": True})
                return {"name": device["name"], "synced": True}
            finally:
                _close(handle)

        synced, skipped = [], []
        results = _in_threads(lights, worker, COMMAND_DEADLINE)
        _persist_discoveries()
        for device, result in zip(lights, results):
            if result.get("synced"):
                synced.append(device["name"])
            else:
                skipped.append(device["name"])
        if synced:
            try:
                _write_text_atomic(applied_path, color + "\n")
            except OSError:
                pass
    return {"ok": True, "synced": synced, "skipped": skipped}


def cmd_config(args):
    path = config_path()
    with _ConfigLock():
        config = _update_config(args, path)
    return _config_result(args, config, path)


def _update_config(args, path):
    config = load_config(path)
    setting, value = args.setting, str(args.value)
    if setting in ("sync_theme", "off_on_shutdown"):
        if value not in ("on", "off"):
            raise TuyaError(f"{setting} expects on or off")
        config[setting] = value == "on"
    elif setting == "sync_mode":
        if value not in SYNC_MODES:
            raise TuyaError(f"sync_mode expects one of: {', '.join(SYNC_MODES)}")
        config["sync_mode"] = value
    elif setting == "custom_color":
        config["custom_color"] = to_hex(*parse_hex(value))
    else:
        raise TuyaError(f"Unknown setting '{setting}'")
    save_config(config, path)
    return config


def _config_result(args, config, path):
    setting, value = args.setting, str(args.value)
    apply_custom = (
        (setting == "sync_theme" and config["sync_theme"])
        or setting == "custom_color"
        or (setting == "sync_mode" and value == "custom")
    )
    result = {
        "ok": True,
        "sync_theme": config["sync_theme"],
        "sync_mode": config["sync_mode"],
        "custom_color": config["custom_color"],
        "off_on_shutdown": config["off_on_shutdown"],
        "config_path": path,
    }
    if apply_custom and config["sync_theme"] and config["sync_mode"] == "custom":
        # A fixed colour is applied right away; a failing lamp must not
        # make the saved setting look like it failed.
        try:
            applied = cmd_sync_theme(
                argparse.Namespace(color=config["custom_color"], force=True, latest=False)
            )
            result["synced"] = applied.get("synced", [])
        except Exception:
            result["synced"] = []
    return result


SHUTDOWN_MARKERS = ("/run/systemd/shutdown/scheduled", "/run/nologin")


def system_is_stopping(run=subprocess.run, exists=os.path.exists):
    """True while the machine is shutting down, rebooting or halting.

    Late in a shutdown the bus can already be gone and systemctl prints
    nothing on stdout. Then fall back to the files systemd and shutdown(8)
    leave behind (a scheduled shutdown, /run/nologin). Without such a marker
    the answer is "not stopping": a missed lights-off is better than turning
    the lights off on a manual service restart.
    """

    def systemctl(*cmd):
        done = run(
            ["systemctl", *cmd],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=3,
        )
        return done.stdout or ""

    try:
        state = systemctl("is-system-running").strip()
        if state == "stopping":
            return True
        if state == "":
            return any(exists(path) for path in SHUTDOWN_MARKERS)
        jobs = systemctl("list-jobs", "--no-legend")
    except (OSError, subprocess.SubprocessError):
        return any(exists(path) for path in SHUTDOWN_MARKERS)
    return any(target in jobs for target in SHUTDOWN_TARGETS)


def cmd_shutdown_hook(args):
    """Turn every light off when the machine shuts down. Never fails."""
    try:
        config = load_config()
        if not config["off_on_shutdown"]:
            return {"ok": True, "skipped": "off_on_shutdown is off"}
        lights = [d for d in config["devices"] if d["type"] == "light"]
        if not lights:
            return {"ok": True, "skipped": "no lights"}
        if not system_is_stopping():
            return {"ok": True, "skipped": "the system is not shutting down"}
        _tinytuya()

        def worker(device):
            handle = _open(device, persist=True)
            try:
                run_light_action(device, handle, "off")
                return {"name": device["name"], "online": True}
            finally:
                _close(handle)

        results = _in_threads(lights, worker, SHUTDOWN_DEADLINE)
        return {"ok": True, "off": [r["name"] for r in results if r.get("online")]}
    except BaseException as exc:  # a hook must never block the shutdown
        return {"ok": True, "skipped": f"{type(exc).__name__}: {exc}"}


def _vacuum_dps_from_mapping(mapping):
    if not isinstance(mapping, dict) or not mapping:
        return dict(DEFAULT_VACUUM_DPS)
    by_code = {}
    for dp, info in mapping.items():
        if isinstance(info, dict) and info.get("code"):
            by_code.setdefault(str(info["code"]), str(dp))
    dps = {}
    for name, codes in VACUUM_CODES.items():
        dps[name] = next((by_code[c] for c in codes if c in by_code), None)
    return dps


def _discover_worker(device):
    found = _discover(device)
    return {} if found is None else {"ip": found[0], "version": found[1]}


def cmd_import(args):
    path = os.path.abspath(os.path.expanduser(args.path))
    try:
        with open(path, "r", encoding="utf-8") as handle:
            raw_devices = json.load(handle)
    except (OSError, ValueError) as exc:
        raise TuyaError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(raw_devices, list):
        raise TuyaError(f"{path} is not a list of devices (expected devices.json)")

    snapshot = {}
    snap_path = os.path.join(os.path.dirname(path), "snapshot.json")
    try:
        with open(snap_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        for entry in data.get("devices", []) if isinstance(data, dict) else []:
            if isinstance(entry, dict) and entry.get("id"):
                snapshot[str(entry["id"])] = entry
    except (OSError, ValueError):
        pass

    cfg_path = config_path()

    def merge(config):
        """Return (config with the wizard devices merged in, imported, skipped)."""
        existing = {d["id"]: d for d in config["devices"]}
        imported, skipped = [], []
        for raw in raw_devices:
            if not isinstance(raw, dict):
                continue
            name = str(raw.get("name") or raw.get("id") or "")
            category = str(raw.get("category") or "")
            if category in LIGHT_CATEGORIES:
                kind = "light"
            elif category in VACUUM_CATEGORIES:
                kind = "vacuum"
            else:
                skipped.append({"name": name, "category": category})
                continue
            dev_id = str(raw.get("id") or "").strip()
            key = str(raw.get("key") or "").strip()
            if not dev_id or not key:
                skipped.append({"name": name, "category": category})
                continue
            snap = snapshot.get(dev_id, {})
            old = existing.get(dev_id)
            ip = snap.get("ip") or raw.get("ip") or (old or {}).get("ip") or "Auto"
            version = _as_version(
                snap.get("ver") or raw.get("version") or (old or {}).get("version")
            )
            device = {
                "name": old["name"] if old else name,
                "type": kind,
                "id": dev_id,
                "key": key,
                "ip": ip,
                "version": version,
            }
            if kind == "vacuum":
                if old and old.get("type") == "vacuum":
                    device["dps"] = old["dps"]
                else:
                    device["dps"] = _vacuum_dps_from_mapping(raw.get("mapping"))
            existing[dev_id] = device
            imported.append(device["name"])
        order = {d["id"]: i for i, d in enumerate(config["devices"])}
        config["devices"] = sorted(
            existing.values(), key=lambda d: order.get(d["id"], len(order))
        )
        config["version"] = CONFIG_VERSION
        return config, imported, skipped

    # Look up the LAN address and version of devices that would still be on
    # "Auto" before taking the config lock (a scan takes seconds). Devices that
    # cannot be found now stay on "Auto" and resolve on first contact.
    discovered = {}
    preview, _, _ = merge(load_config(cfg_path))
    pending = [d for d in preview["devices"] if _is_auto(d)]
    if pending and tinytuya_installed():
        results = _in_threads(pending, _discover_worker, COMMAND_DEADLINE)
        for device, result in zip(pending, results):
            if isinstance(result, dict) and "ip" in result:
                discovered[device["id"]] = (result["ip"], result["version"])

    with _ConfigLock():
        config, imported, skipped = merge(load_config(cfg_path))
        for device in config["devices"]:
            if _is_auto(device) and device["id"] in discovered:
                device["ip"], device["version"] = discovered[device["id"]]
        save_config(config, cfg_path)
    return {
        "ok": True,
        "imported": imported,
        "skipped": skipped,
        "config_path": cfg_path,
    }


# ---------------------------------------------------------------- CLI


class _JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise TuyaError(message)


def build_parser():
    parser = _JsonParser(
        prog="mixtap3_tuya.py",
        description="Control Tuya lights and robot vacuums (JSON output).",
    )
    sub = parser.add_subparsers(dest="command", required=True, parser_class=_JsonParser)

    sub.add_parser("status", help="state of every configured device")

    light = sub.add_parser("light", help="control lights")
    light.add_argument("--device", help="light name (default: all lights)")
    light.add_argument(
        "action", choices=["on", "off", "toggle", "brightness", "color", "white"]
    )
    light.add_argument("value", nargs="?", help="percentage or #rrggbb")
    light.add_argument("--temp", help="white temperature 0-100 (0 warm), default 50")
    light.add_argument("--brightness", help="white brightness 0-100, default 100")

    vacuum = sub.add_parser("vacuum", help="control robot vacuums")
    vacuum.add_argument("--device", help="vacuum name (default: all vacuums)")
    vacuum.add_argument("action", choices=["start", "pause", "dock", "suction"])
    vacuum.add_argument("value", nargs="?", help="suction level")

    sync = sub.add_parser("sync-theme", help="set the lights that are on to a colour")
    sync.add_argument("--color", required=True)
    sync.add_argument("--force", action="store_true")
    sync.add_argument(
        "--latest",
        action="store_true",
        help="apply the newest colour from the sync state file (used by the theme applier)",
    )

    config = sub.add_parser("config", help="change settings")
    config.add_argument(
        "setting",
        choices=["sync_theme", "sync_mode", "custom_color", "off_on_shutdown"],
    )
    config.add_argument(
        "value", help="on|off, a sync mode (wallpaper|complementary|custom) or #rrggbb"
    )

    sub.add_parser(
        "shutdown-hook", help="turn the lights off when the system shuts down (systemd)"
    )

    imp = sub.add_parser("import", help="import devices.json from tinytuya wizard")
    imp.add_argument("path")
    return parser


COMMANDS = {
    "status": cmd_status,
    "light": cmd_light,
    "vacuum": cmd_vacuum,
    "sync-theme": cmd_sync_theme,
    "config": cmd_config,
    "shutdown-hook": cmd_shutdown_hook,
    "import": cmd_import,
}


def run(argv):
    """Run one command and return its JSON-serialisable result."""
    try:
        args = build_parser().parse_args(argv)
        return COMMANDS[args.command](args)
    except TuyaError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    result = run(argv)
    print(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()
    if argv[:1] == ["shutdown-hook"]:
        return 0  # never hold up the shutdown
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
