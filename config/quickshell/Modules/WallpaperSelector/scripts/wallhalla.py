#!/usr/bin/env python3
"""Wallhalla source for the WallpaperSelector.

Subcommands (called from QML with an argv array, never a shell string):
  list [--section best]
      Prints one TSV line per wallpaper of the section:
        title \\t preview_url \\t download_url \\t dest_filename \\t search_text \\t res_label
      preview_url  = small variant (800w) used as the card thumbnail.
      download_url = 3840w variant when available (the site's "4K UHD"
                     download), otherwise the largest available variant.
      dest_filename = file name to use under ~/Pictures/Wallpapers.
      If the API is unreachable, falls back to listing ~/Pictures/Wallpapers
      (preview/download are then plain local paths).

  download <url> <dest>
      Downloads <url> to <dest> (skips when <dest> already exists and is
      non-empty). Only https://wallhalla.com/storage/ URLs are accepted.
"""
import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://wallhalla.com"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126 Safari/537.36")
LOCAL_DIR = Path.home() / "Pictures" / "Wallpapers"
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def fetch_json(url: str, timeout: int = 15) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def slug(text: str) -> str:
    text = re.sub(r"[^\w\s.-]", "", text or "", flags=re.UNICODE).strip()
    return re.sub(r"\s+", "-", text) or "sin-titulo"


def clean(field: str) -> str:
    return re.sub(r"[\t\r\n]", " ", str(field)).strip()


def remote_lines(section: str) -> list[str]:
    items, cursor = [], None
    while True:
        qs = {"limit": 100}
        if cursor:
            qs["cursor"] = cursor
        data = fetch_json(f"{BASE}/api/catalogue/{section}?{urllib.parse.urlencode(qs)}")
        items.extend(data["items"])
        cursor = data.get("nextCursor")
        if not cursor:
            break

    lines = []
    for it in items:
        images = it.get("images") or {}
        widths = sorted(images.get("widths") or [])
        if not widths or not images.get("base"):
            continue
        fmt = "webp" if "webp" in (images.get("formats") or []) else str(images["formats"][0])
        preview_w = 800 if 800 in widths else min(widths, key=lambda w: (abs(w - 800), w))
        download_w = 3840 if 3840 in widths else widths[-1]
        preview = f"{BASE}{images['base']}{preview_w}.{fmt}"
        download = f"{BASE}{images['base']}{download_w}.{fmt}"
        dest_name = f"N{int(it.get('no') or 0):03d}-{slug(it.get('title'))}-{download_w}w.{fmt}"
        search = " ".join([str(it.get("title") or ""), str(it.get("category") or ""),
                           " ".join(it.get("tags") or []), str(it.get("no") or "")]).lower()
        res_label = f"{it.get('width')}x{it.get('height')}" if it.get("width") else ""
        lines.append("\t".join(clean(x) for x in
                               [it.get("title") or "Wallhalla", preview, download, dest_name, search, res_label]))
    return lines


def local_lines() -> list[str]:
    lines = []
    if LOCAL_DIR.is_dir():
        for p in sorted(LOCAL_DIR.rglob("*")):
            if p.is_file() and p.suffix.lower() in IMG_EXTS:
                lines.append("\t".join(clean(x) for x in
                                       [p.name, f"file://{p}", str(p), p.name, p.name.lower(), "local"]))
    return lines


def cmd_list(section: str) -> int:
    try:
        lines = remote_lines(section)
    except Exception as e:  # noqa: BLE001 - offline fallback below is the point
        print(f"wallhalla.py: API no disponible ({e}), usando carpeta local", file=sys.stderr)
        lines = []
    if not lines:
        lines = local_lines()
    print("\n".join(lines))
    return 0


def cmd_download(url: str, dest: str) -> int:
    if not url.startswith("https://wallhalla.com/storage/"):
        print(f"wallhalla.py: URL no permitida: {url}", file=sys.stderr)
        return 2
    dest_path = Path(dest).expanduser()
    if dest_path.exists() and dest_path.stat().st_size > 0:
        return 0
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest_path.with_suffix(dest_path.suffix + ".part")
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
                while chunk := r.read(1 << 16):
                    f.write(chunk)
            tmp.replace(dest_path)
            return 0
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError) as e:
            print(f"wallhalla.py: intento {attempt + 1} falló: {e}", file=sys.stderr)
            time.sleep(1 + attempt * 2)
    tmp.unlink(missing_ok=True)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("--section", default="best")
    p_dl = sub.add_parser("download")
    p_dl.add_argument("url")
    p_dl.add_argument("dest")
    args = parser.parse_args()
    if args.cmd == "list":
        return cmd_list(args.section)
    return cmd_download(args.url, args.dest)


if __name__ == "__main__":
    raise SystemExit(main())
