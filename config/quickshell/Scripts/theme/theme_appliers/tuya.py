import json
import os
import re
import subprocess
import sys
import tempfile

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


def _sync_color_path(home):
    override = os.environ.get("MIXTAP3_TUYA_SYNC_COLOR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(str(home), ".cache", "mixtap3", "tuya_sync_color")


def _store_color(path, color):
    """Write the wanted colour atomically; the helper reads it under its lock."""
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tuya-", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(color + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def apply(home, colors):
    """Push the accent (or its complement) to the Tuya lights without blocking the theme run.

    Never raises: a missing config, an unplugged lamp or a missing tinytuya
    must not affect the other appliers.
    """
    try:
        with open(_config_path(home), "r", encoding="utf-8") as handle:
            config = json.load(handle)
        if not config.get("sync_theme", False):
            return
        devices = config.get("devices")
        if not any(
            isinstance(d, dict) and d.get("type") == "light" for d in devices or []
        ):
            return
        mode = config.get("sync_mode", "wallpaper")
        if mode == "custom":
            # A fixed colour is applied when it is chosen; themes leave it alone.
            return
        key = "accentComplementary" if mode == "complementary" else "accent"
        accent = sanitize_color(colors[key])
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
            return
        try:
            _store_color(_sync_color_path(home), accent.lower())
        except OSError:
            pass
        subprocess.Popen(
            [sys.executable, HELPER, "sync-theme", "--color", accent, "--latest"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        return
