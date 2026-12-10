#!/usr/bin/env python3
import sys

sys.dont_write_bytecode = True

import re
import shutil
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import mixtap3_components as components


def lua_string(value):
    """Quote a value so it can be used as a Lua string literal.

    The theme name comes from the saved settings and is written into
    envs.lua, so a quote or a backslash in it would otherwise produce a
    broken file.
    """
    escaped = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )
    return f'"{escaped}"'


def _apply_sddm_cursor(theme_name, size, home, sddm_conf=None):
    """Mirror the session cursor into SDDM's own config.

    SDDM reads Theme.CursorTheme/CursorSize from sddm.conf before starting
    the display server, so the greeter theme cannot set this itself. The
    snippet goes to /etc/sddm.conf.d/mixtap3-cursor.conf, which needs root:
    try a direct write (root/installer), then passwordless sudo (cached
    credentials); otherwise leave a ready-to-install copy in the cache.
    """
    if not re.fullmatch(r"[A-Za-z0-9._-]+", theme_name or ""):
        print(f"Warning: invalid cursor theme name for SDDM: {theme_name!r}", file=sys.stderr)
        return
    try:
        size_int = int(size)
    except (TypeError, ValueError):
        print(f"Warning: invalid cursor size for SDDM: {size!r}", file=sys.stderr)
        return
    if not 8 <= size_int <= 128:
        print(f"Warning: cursor size out of range for SDDM: {size_int}", file=sys.stderr)
        return

    content = f"[Theme]\nCursorTheme={theme_name}\nCursorSize={size_int}\n"
    target = sddm_conf or Path("/etc/sddm.conf.d/mixtap3-cursor.conf")

    staged = home / ".cache" / "quickshell" / "sddm-cursor.conf"
    try:
        staged.parent.mkdir(parents=True, exist_ok=True)
        staged.write_text(content, encoding="utf-8")
    except OSError as exc:
        print(f"Warning: failed to stage SDDM cursor config: {exc}", file=sys.stderr)
        return

    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return
    except OSError:
        pass

    if shutil.which("sudo"):
        try:
            subprocess.run(
                ["sudo", "-n", "mkdir", "-p", str(target.parent)],
                capture_output=True,
                check=False,
            )
            result = subprocess.run(
                ["sudo", "-n", "install", "-m", "644", str(staged), str(target)],
                capture_output=True,
                check=False,
            )
            if result.returncode == 0:
                return
        except Exception:
            pass

    print(
        f"Warning: could not write SDDM cursor config to {target}; "
        f"install {staged} there with sudo to mirror the cursor on the login screen",
        file=sys.stderr,
    )


def apply_cursor(theme_name, size, home=None, is_enabled=None, sddm_conf=None):
    """Apply the cursor theme when the cursor component is enabled."""
    if is_enabled is None:
        is_enabled = components.enabled
    if not is_enabled("cursor"):
        return

    home = home or Path.home()

    # 1. Update GTK globally via gsettings
    subprocess.run(
        ["gsettings", "set", "org.gnome.desktop.interface", "cursor-theme", theme_name],
        capture_output=True,
    )
    subprocess.run(
        ["gsettings", "set", "org.gnome.desktop.interface", "cursor-size", size],
        capture_output=True,
    )

    # 2. Update ~/.icons/default/index.theme
    icons_dir = home / ".icons" / "default"
    icons_dir.mkdir(parents=True, exist_ok=True)
    index_theme_path = icons_dir / "index.theme"

    content = f"[Icon Theme]\nInherits={theme_name}\n"
    index_theme_path.write_text(content, encoding="utf-8")

    # 3. Update ~/.config/hypr/envs.lua for persistence across reboots
    envs_lua = home / ".config" / "hypr" / "envs.lua"
    if envs_lua.is_file():
        try:
            content = envs_lua.read_text(encoding="utf-8")
            # The replacement is a function so the value is inserted literally.
            # A backslash or a quote in the theme name would otherwise be
            # treated as an escape sequence by re.sub and break the file.
            theme_literal = lua_string(theme_name)
            size_literal = lua_string(size)
            content = re.sub(
                r'hl\.env\("XCURSOR_THEME", ".*?"\)',
                lambda _: f"hl.env(\"XCURSOR_THEME\", {theme_literal})",
                content,
            )
            content = re.sub(
                r'hl\.env\("HYPRCURSOR_THEME", ".*?"\)',
                lambda _: f"hl.env(\"HYPRCURSOR_THEME\", {theme_literal})",
                content,
            )
            content = re.sub(
                r'hl\.env\("XCURSOR_SIZE", ".*?"\)',
                lambda _: f"hl.env(\"XCURSOR_SIZE\", {size_literal})",
                content,
            )
            content = re.sub(
                r'hl\.env\("HYPRCURSOR_SIZE", ".*?"\)',
                lambda _: f"hl.env(\"HYPRCURSOR_SIZE\", {size_literal})",
                content,
            )
            envs_lua.write_text(content, encoding="utf-8")
        except Exception as exc:
            print(f"Warning: Failed to update envs.lua: {exc}", file=sys.stderr)

    # 4. Apply via hyprctl (runtime)
    subprocess.run(["hyprctl", "setcursor", theme_name, size], capture_output=True)

    # 5. Mirror into SDDM so the login screen uses the same cursor
    if is_enabled("sddm"):
        _apply_sddm_cursor(theme_name, size, home, sddm_conf=sddm_conf)


def main():
    if len(sys.argv) < 3:
        print("Usage: apply_cursor.py <ThemeName> <Size>")
        sys.exit(1)

    try:
        apply_cursor(sys.argv[1], sys.argv[2])
    except components.ComponentError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
