#!/usr/bin/env python3
"""Fetch Tuya local keys with the Smart Life QR login (no developer project).

Uses Tuya's official device sharing SDK (`tuya-device-sharing-sdk`) with the
public client id that Home Assistant uses. Writes a tinytuya-wizard style
`devices.json` that `mixtap3_tuya.py import` understands. Keys, tokens and the
user id are never printed.
"""

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLIENT_ID = "HA_3y9q4ak7g4ephrvke"
SCHEMA = "haauthorize"
VENV = "~/.local/share/mixtap3/tuya-sdk"
POLL_SECONDS = 2.0

SETUP_HELP = f"""The Tuya sharing SDK (tuya_sharing) is not installed.

Set up its virtual environment once:

  python -m venv --system-site-packages {VENV}
  {VENV}/bin/pip install tuya-device-sharing-sdk qrcode

Then run this script with that interpreter:

  {VENV}/bin/python {Path(__file__).resolve()} --user-code <CODE>"""


class LoginError(Exception):
    pass


def load_sdk():
    try:
        from tuya_sharing import LoginControl, Manager
    except ImportError:
        return None
    logging.getLogger("tuya_sharing").setLevel(logging.WARNING)
    return LoginControl, Manager


def api_error(response):
    if not isinstance(response, dict):
        return "unexpected response from the Tuya API"
    msg = response.get("msg") or "unknown error"
    code = response.get("code")
    return f"{msg} (code {code})" if code is not None else str(msg)


def request_qr_token(login, user_code):
    response = login.qr_code(CLIENT_ID, SCHEMA, user_code)
    if not isinstance(response, dict) or not response.get("success"):
        raise LoginError(
            f"Tuya rejected the login request: {api_error(response)}. "
            "Check the User Code (Smart Life: Me, Settings, Account and Security)."
        )
    token = (response.get("result") or {}).get("qrcode")
    if not token:
        raise LoginError("Tuya did not return a QR token.")
    return token


def show_qr(content):
    try:
        import qrcode

        qr = qrcode.QRCode(border=1)
        qr.add_data(content)
        qr.make(fit=True)
        qr.print_ascii(invert=True)
        return
    except ImportError:
        pass
    except Exception:
        pass
    exe = shutil.which("qrencode")
    if exe:
        try:
            subprocess.run([exe, "-t", "ANSIUTF8", content], check=True, timeout=10)
            return
        except (OSError, subprocess.SubprocessError):
            pass
    print("No QR renderer found (pip install qrcode, or install qrencode).")
    print("Generate a QR code from this text and scan it:")
    print(content)


def wait_for_login(login, token, user_code, timeout, sleep=time.sleep, clock=time.monotonic):
    deadline = clock() + timeout
    while True:
        ok, result = login.login_result(token, CLIENT_ID, user_code)
        if ok:
            return result
        if clock() >= deadline:
            raise LoginError(f"Timed out after {timeout:g} s waiting for the QR scan.")
        sleep(POLL_SECONDS)


def build_entry(device):
    entry = {
        "id": device.id,
        "name": device.name,
        "key": getattr(device, "local_key", "") or "",
        "category": getattr(device, "category", "") or "",
        "product_name": getattr(device, "product_name", "") or "",
        "mapping": {
            str(dp): {"code": spec["status_code"]}
            for dp, spec in (getattr(device, "local_strategy", None) or {}).items()
            if isinstance(spec, dict) and spec.get("status_code")
        },
    }
    # No "ip": CustomerDevice.ip from the cloud is the public WAN address, not
    # the LAN one. Leaving it out lets import use snapshot.json or auto-detect.
    return entry


def fetch_devices(manager_cls, user_code, result):
    manager = manager_cls(
        CLIENT_ID,
        user_code,
        result.get("terminal_id", ""),
        result.get("endpoint", ""),
        result,
    )
    manager.update_device_cache()
    return [build_entry(d) for d in manager.device_map.values()]


def write_private_json(path, data):
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.exists():
        bak = path.with_name(path.name + ".bak")
        shutil.copyfile(path, bak)
        os.chmod(bak, 0o600)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".devices-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def print_summary(devices):
    print(f"{'NAME':<28} {'CATEGORY':<10} {'ID':<26} KEY")
    for dev in devices:
        has_key = "yes" if dev["key"] else "no"
        print(f"{dev['name'][:28]:<28} {dev['category']:<10} {dev['id']:<26} key: {has_key}")


def strip_keys(value):
    if isinstance(value, dict):
        return {k: strip_keys(v) for k, v in value.items() if k != "key"}
    if isinstance(value, list):
        return [strip_keys(v) for v in value]
    return value


def run_import(path):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import mixtap3_tuya

    return strip_keys(mixtap3_tuya.run(["import", str(path)]))


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--user-code", help="User Code from Smart Life (Me, Settings, Account and Security); asked interactively if omitted")
    parser.add_argument("--out", default="~/tuya-setup", help="output directory (default ~/tuya-setup)")
    parser.add_argument("--timeout", type=float, default=180, help="seconds to wait for the scan (default 180)")
    parser.add_argument("--import", dest="do_import", action="store_true", help="import the devices into Mixtap3 afterwards")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    sdk = load_sdk()
    if sdk is None:
        print(SETUP_HELP, file=sys.stderr)
        return 1
    login_cls, manager_cls = sdk
    user_code = args.user_code
    if not user_code:
        try:
            user_code = input(
                "Smart Life User Code (Me > Settings > Account and Security > User Code): "
            ).strip()
        except (KeyboardInterrupt, EOFError):
            print("\nCancelled.", file=sys.stderr)
            return 130
        if not user_code:
            print("Error: a User Code is required.", file=sys.stderr)
            return 1
    args.user_code = user_code
    try:
        login = login_cls()
        token = request_qr_token(login, args.user_code)
        print("Scan this QR code with Smart Life (Me, scan icon top right) and confirm:\n")
        show_qr(f"tuyaSmart--qrLogin?token={token}")
        print(f"\nWaiting up to {args.timeout:g} s for the scan...")
        result = wait_for_login(login, token, args.user_code, args.timeout)
        devices = fetch_devices(manager_cls, args.user_code, result)
        if not devices:
            raise LoginError("Login worked but the account has no devices.")
        path = Path(args.out).expanduser() / "devices.json"
        write_private_json(path, devices)
    except KeyboardInterrupt:
        print("\nCancelled.", file=sys.stderr)
        return 130
    except LoginError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"Error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    print_summary(devices)
    print(f"\nWrote {path} (mode 0600). It contains the device keys: delete it when done.")
    if args.do_import:
        result = run_import(path)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok") else 1
    print(f"Next: python {Path(__file__).resolve().parent / 'mixtap3_tuya.py'} import {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
