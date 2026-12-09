import json
import os
import re
import subprocess
import sys

from color_utils import sanitize_color

HELPER = os.path.normpath(
    os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "..",
        "..",
        "tuya",
        "mixtap3_tuya.py",
    )
)


def _config_path(home):
    override = os.environ.get("MIXTAP3_TUYA_CONFIG")
    if override:
        return os.path.expanduser(override)
    return os.path.join(str(home), ".config", "mixtap3", "tuya.json")


def apply(home, colors):
    """Push the accent to the Tuya lights without blocking the theme run.

    Never raises: a missing config, an unplugged lamp or a missing tinytuya
    must not affect the other appliers.
    """
    try:
        with open(_config_path(home), "r", encoding="utf-8") as handle:
            config = json.load(handle)
        if not config.get("sync_theme", True):
            return
        devices = config.get("devices")
        if not any(
            isinstance(d, dict) and d.get("type") == "light" for d in devices or []
        ):
            return
        accent = sanitize_color(colors["accent"])
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
            return
        subprocess.Popen(
            [sys.executable, HELPER, "sync-theme", "--color", accent],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        return
