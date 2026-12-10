#!/usr/bin/env python3
"""Fetch Tuya local keys with the Smart Life QR login (no developer project).

Uses Tuya's official device sharing SDK (`tuya-device-sharing-sdk`) with the
public client id that Home Assistant uses. Writes a tinytuya-wizard style
`devices.json` that `mixtap3_tuya.py import` understands. Keys, tokens and the
user id are never printed.
"""

import argparse
import io
import json
import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

CLIENT_ID = "HA_3y9q4ak7g4ephrvke"
SCHEMA = "haauthorize"
VENV = "~/.local/share/mixtap3/tuya-sdk"
POLL_SECONDS = 2.0
USER_CODE_ENV = "MIXTAP3_TUYA_USER_CODE"  # json mode: keeps the code out of argv
PIP_PACKAGES = ["tuya-device-sharing-sdk", "qrcode"]
SETUP_TIMEOUT = 600  # seconds for venv creation and pip install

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


def qr_matrix(content):
    """Return the QR code as rows of "0"/"1" characters (no border), or None."""
    try:
        import qrcode

        qr = qrcode.QRCode(border=0)
        qr.add_data(content)
        qr.make(fit=True)
        return ["".join("1" if cell else "0" for cell in row) for row in qr.get_matrix()]
    except Exception:
        return None


def _ascii_qr(content):
    """Render the QR as text without printing, so a failure prints nothing."""
    try:
        import qrcode

        qr = qrcode.QRCode(border=1)
        qr.add_data(content)
        qr.make(fit=True)
        buffer = io.StringIO()
        qr.print_ascii(out=buffer, invert=True)
        return buffer.getvalue()
    except Exception:
        return None


def _qrencode_qr(content):
    exe = shutil.which("qrencode")
    if not exe:
        return None
    try:
        done = subprocess.run(
            [exe, "-t", "ANSIUTF8", content],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout or None


def show_qr(content):
    # Each renderer returns its whole output or None; only one is printed.
    rendered = _ascii_qr(content) or _qrencode_qr(content)
    if rendered:
        print(rendered, end="" if rendered.endswith("\n") else "\n")
        return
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


def venv_dir():
    return os.path.expanduser(VENV)


def venv_python():
    return os.path.join(venv_dir(), "bin", "python")


def venv_is_broken(venv=None):
    """True when the venv directory exists but its interpreter does not run."""
    venv = venv or venv_dir()
    if not os.path.isdir(venv):
        return False
    try:
        done = subprocess.run(
            [os.path.join(venv, "bin", "python"), "-c", "pass"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    return done.returncode != 0


def setup_commands(venv=None, clear=False):
    """Argument arrays that create the SDK virtual environment (no shell).

    `clear` rebuilds a broken environment (for example after a Python upgrade).
    """
    venv = venv or venv_dir()
    return [
        [
            sys.executable,
            "-m",
            "venv",
            *(["--clear"] if clear else []),
            "--system-site-packages",
            venv,
        ],
        [
            os.path.join(venv, "bin", "pip"),
            "install",
            "--upgrade",
            "--disable-pip-version-check",
            *PIP_PACKAGES,
        ],
    ]


def _raise_interrupt(signum, frame):
    raise KeyboardInterrupt


def emit(event, **fields):
    """Print one machine-readable JSON line (json mode)."""
    print(json.dumps({"event": event, **fields}, ensure_ascii=False))
    sys.stdout.flush()


def _has_sdk(python):
    """True when `python` can import both the SDK and qrcode."""
    try:
        done = subprocess.run(
            [python, "-c", "import tuya_sharing, qrcode"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


def run_check():
    """Tell the UI which interpreter has the SDK, if any."""
    venv_py = venv_python()
    if os.path.exists(venv_py) and _has_sdk(venv_py):
        emit("check", ready=True, python=venv_py)
    elif _has_sdk(sys.executable):
        emit("check", ready=True, python=sys.executable)
    else:
        emit("check", ready=False, python=venv_py)
    return 0


def run_setup(runner=subprocess.run):
    """Create or update the SDK virtual environment, emitting progress."""
    steps = [
        ("venv", "Creating the Python environment..."),
        ("pip", "Installing the Tuya login packages..."),
    ]
    try:
        for (step, text), command in zip(steps, setup_commands(clear=venv_is_broken())):
            emit("setup", step=step, message=text)
            done = runner(
                command,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=SETUP_TIMEOUT,
            )
            if done.returncode != 0:
                lines = (done.stderr or done.stdout or "").strip().splitlines()
                detail = lines[-1] if lines else f"exit status {done.returncode}"
                emit("error", message=f"Setup failed ({step}): {detail}")
                return 1
    except (OSError, subprocess.SubprocessError) as exc:
        emit("error", message=f"Setup failed: {exc}")
        return 1
    emit("setup_done", python=venv_python())
    return 0


def run_json_login(args, sdk):
    """Login with JSON-line events; devices go to a private temp dir and are imported."""
    login_cls, manager_cls = sdk
    user_code = (os.environ.pop(USER_CODE_ENV, "") or args.user_code or "").strip()
    if not user_code:
        emit("error", message="A User Code is required.")
        return 1
    try:
        login = login_cls()
        token = request_qr_token(login, user_code)
        matrix = qr_matrix(f"tuyaSmart--qrLogin?token={token}")
        if matrix is None:
            raise LoginError("The qrcode package is missing; run the login setup again.")
        emit("qr", matrix=matrix)
        emit("waiting", timeout=args.timeout)
        result = wait_for_login(login, token, user_code, args.timeout)
        devices = fetch_devices(manager_cls, user_code, result)
        if not devices:
            raise LoginError("Login worked but the account has no devices.")
        if args.out:
            imported = _write_and_import(Path(args.out).expanduser() / "devices.json", devices)
        else:
            with tempfile.TemporaryDirectory(prefix="mixtap3-tuya-") as tmp:
                os.chmod(tmp, 0o700)
                imported = _write_and_import(Path(tmp) / "devices.json", devices)
    except KeyboardInterrupt:
        emit("error", message="Cancelled.")
        return 130
    except LoginError as exc:
        emit("error", message=str(exc))
        return 1
    except Exception as exc:
        emit("error", message=f"{type(exc).__name__}: {exc}")
        return 1
    emit(
        "done",
        devices=len(imported.get("imported", [])),
        names=imported.get("imported", []),
        skipped=len(imported.get("skipped", [])),
    )
    return 0


def _write_and_import(path, devices):
    write_private_json(path, devices)
    result = run_import(path)
    if not result.get("ok"):
        raise LoginError(str(result.get("error") or "Import failed."))
    if not result.get("imported"):
        raise LoginError("The account has no lights or vacuums to import.")
    return result


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--user-code", help="User Code from Smart Life (Me, Settings, Account and Security); asked interactively if omitted")
    parser.add_argument("--out", default=None, help="output directory (default ~/tuya-setup; with --json a private temp dir that is removed after the import)")
    parser.add_argument("--timeout", type=float, default=180, help="seconds to wait for the scan (default 180)")
    parser.add_argument("--import", dest="do_import", action="store_true", help="import the devices into Mixtap3 afterwards")
    parser.add_argument("--json", action="store_true", help="machine-readable JSON-line events on stdout; imports the devices (used by the shell)")
    parser.add_argument("--check", action="store_true", help="with --json: report which interpreter has the SDK")
    parser.add_argument("--setup", action="store_true", help="with --json: create or update the SDK virtual environment")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.check:
        return run_check()
    if args.setup:
        return run_setup()
    sdk = load_sdk()
    if args.json:
        # A plain SIGTERM would skip the cleanup of the temp dir with the keys.
        signal.signal(signal.SIGTERM, _raise_interrupt)
        if sdk is None:
            emit("error", code="no_sdk", message="The Tuya login component is not installed.")
            return 1
        return run_json_login(args, sdk)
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
        path = Path(args.out or "~/tuya-setup").expanduser() / "devices.json"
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
