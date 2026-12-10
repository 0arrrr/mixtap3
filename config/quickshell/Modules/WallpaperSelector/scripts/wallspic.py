#!/usr/bin/env python3
"""Wallspic source for the WallpaperSelector.

Subcommands (called from QML with an argv array, never a shell string):
  list [--page N] [--query TEXT]
      One TSV line per wallpaper (same 7-field protocol as wallcrad.py):
        title \\t preview_url \\t download_url \\t dest_filename \\t search_text \\t res_label \\t fallback_url
      plus a leading meta line `#next\\t<page|0>` for infinite scroll.
      Without query: album https://wallspic.com/album/3840x2160?page=N
      With query: https://wallspic.com/search/<quoted query>?page=N
      The page HTML embeds `window.mainAdaptiveGallery = {...}` JSON with
      per-item thumbnail, labels and dimensions; the full-size crop URL is
      derived from the thumbnail (previews->crops, size suffix->3840x2160).
      If the site is unreachable, page 1 falls back to listing
      ~/Pictures/Wallpapers (preview/download are then plain local paths).

  download <url> <dest> [fallback_url]
      Downloads <url> to <dest> (skips when a non-empty dest variant already
      exists), correcting the extension from the response Content-Type. A
      .jpg 404 retries as .png (some crops are PNG-only), then the preview
      fallback. Only img*.wallspic.com crops/previews URLs are accepted.
"""
import argparse
import http.client
import json
import math
from concurrent.futures import ThreadPoolExecutor
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://wallspic.com"
ALBUM = f"{BASE}/album/3840x2160"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126 Safari/537.36")
LOCAL_DIR = Path.home() / "Pictures" / "Wallpapers"
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
ALLOWED_PREFIXES = (
    "https://img1.wallspic.com/crops/",
    "https://img2.wallspic.com/crops/",
    "https://img3.wallspic.com/crops/",
    "https://img1.wallspic.com/previews/",
    "https://img2.wallspic.com/previews/",
    "https://img3.wallspic.com/previews/",
)
CONTENT_TYPE_EXTS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/avif": ".avif",
    "image/gif": ".gif",
}


def clean(field: str) -> str:
    return re.sub(r"[\t\r\n]", " ", str(field)).strip()


def safe_id(value) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "-", str(value or ""))


def dimension(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


# Colour filtering is client-side: an item matches when its dominant
# colour (color_css from the gallery JSON) is within this weighted RGB
# distance of the selected swatch colour.
COLOR_THRESHOLD = 90.0
SCAN_WINDOW = 3  # source pages scanned per script page when filtering


def parse_hex(value) -> tuple | None:
    text = str(value or "").strip().lstrip("#")
    if len(text) != 6:
        return None
    try:
        return tuple(int(text[k:k + 2], 16) for k in (0, 2, 4))
    except ValueError:
        return None


def color_distance(a: tuple, b: tuple) -> float:
    return math.sqrt(0.30 * (a[0] - b[0]) ** 2
                     + 0.59 * (a[1] - b[1]) ** 2
                     + 0.11 * (a[2] - b[2]) ** 2)


def matches_color(item_color, target_hex: str) -> bool:
    target = parse_hex(target_hex)
    own = parse_hex(item_color)
    if target is None or own is None:
        return False
    return color_distance(own, target) <= COLOR_THRESHOLD


def scan_pages(page: int) -> list[int]:
    """Source pages covered by script page `page` when colour-filtering."""
    start = (page - 1) * SCAN_WINDOW + 1
    return list(range(start, start + SCAN_WINDOW))


def album_url(page: int, query: str = "") -> str:
    text = (query or "").strip()
    if text:
        base = f"{BASE}/search/{urllib.parse.quote(text, safe='')}"
    else:
        base = ALBUM
    if page and page > 1:
        return f"{base}?page={int(page)}"
    return base


def derived_crop(thumb_url: str) -> str:
    """previews/...-<W>x<H>.jpg -> crops/...-3840x2160.jpg"""
    if not thumb_url:
        return ""
    url = thumb_url.replace("/previews/", "/crops/")
    # Album thumbs end -550x310.jpg; search thumbs end -500x.jpg (no height).
    return re.sub(r"-\d+x\d*\.jpg$", "-3840x2160.jpg", url)


def parse_gallery(html: str) -> list:
    """Extract the normalised item list from window.mainAdaptiveGallery."""
    marker = "window.mainAdaptiveGallery"
    start = html.find(marker)
    if start < 0:
        return []
    brace = html.find("{", start)
    if brace < 0:
        return []
    try:
        data, _ = json.JSONDecoder().raw_decode(html[brace:])
    except (json.JSONDecodeError, ValueError):
        return []
    items = []
    for it in data.get("list") or []:
        thumb = (it.get("thumbnail") or {}).get("link") or ""
        labels = it.get("labels") or {}
        href_title = labels.get("href_title") or ""
        title = href_title.split(",")[0].strip() or "Wallspic"
        original = it.get("original") or {}
        items.append({
            "id": it.get("id") or "",
            "thumb": thumb,
            "crop": derived_crop(thumb),
            "title": title,
            "search": " ".join([
                href_title,
                str(it.get("id") or ""),
                str(it.get("color_css") or ""),
            ]).lower(),
            "width": dimension(original.get("width")),
            "height": dimension(original.get("height")),
            "color": it.get("color_css") or "",
        })
    return items


def items_to_lines(items: list) -> list[str]:
    lines = []
    for it in items or []:
        dest_name = f"wallspic-{safe_id(it.get('id'))}-3840x2160.jpg"
        lines.append("\t".join(clean(x) for x in [
            it.get("title") or "Wallspic",
            it.get("thumb") or "",
            it.get("crop") or "",
            dest_name,
            it.get("search") or "",
            "3840x2160",
            it.get("thumb") or "",
        ]))
    return lines


def fetch_html(url: str, timeout: int = 20) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "ignore")


def local_lines() -> list[str]:
    lines = []
    if LOCAL_DIR.is_dir():
        for p in sorted(LOCAL_DIR.rglob("*")):
            if p.is_file() and p.suffix.lower() in IMG_EXTS:
                lines.append("\t".join(clean(x) for x in
                                       [p.name, f"file://{p}", str(p), p.name,
                                        p.name.lower(), "local", ""]))
    return lines


def cmd_list(page: int, query: str, color: str = "") -> int:
    if page < 1:
        print(f"wallspic.py: página no válida: {page}", file=sys.stderr)
        return 2
    try:
        if not color:
            items = parse_gallery(fetch_html(album_url(page, query)))
            # Empty page = end of the album/search; otherwise next exists.
            print(f"#next\t{page + 1 if items else 0}")
        else:
            # Colour filtering can leave a whole source page empty, so
            # scan a window of source pages per script page and stop once
            # a screenful of matches is collected. #next advances while
            # any scanned page had items at all.
            items = []
            saw_any = False
            # Fetch the window in parallel: serially scanning 5 album
            # pages took >6s, long enough to look like the colour filter
            # was broken (the previous, unfiltered cards stay on screen
            # until the replacement load exits).
            urls = [album_url(p, query) for p in scan_pages(page)]
            with ThreadPoolExecutor(max_workers=len(urls)) as pool:
                futures = [pool.submit(fetch_html, u) for u in urls]
                for index, future in enumerate(futures):
                    try:
                        page_items = parse_gallery(future.result())
                    except Exception:
                        if index == 0 and not saw_any:
                            raise
                        break
                    if page_items:
                        saw_any = True
                    items.extend(it for it in page_items
                                 if matches_color(it["color"], color))
                    if len(items) >= 24:
                        break
            print(f"#next\t{page + 1 if saw_any else 0}")
    except Exception as e:  # noqa: BLE001 - el fallback local es el objetivo
        print(f"wallspic.py: sitio no disponible ({e})", file=sys.stderr)
        print("#next\t0")
        if page == 1:
            lines = local_lines()
            if lines:
                print("\n".join(lines))
        return 0
    lines = items_to_lines(items)
    if lines:
        print("\n".join(lines))
    return 0


def is_allowed(url: str) -> bool:
    return any(url.startswith(prefix) for prefix in ALLOWED_PREFIXES)


def existing_final(dest_path: Path) -> Path | None:
    for candidate in {dest_path, *[dest_path.with_suffix(ext) for ext in
                                      (".jpg", ".png", ".webp", ".avif")]}:
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def download_once(url: str, tmp: Path) -> str:
    """Fetch url into tmp; return its Content-Type (raises on failure)."""
    if not is_allowed(url):
        raise ValueError(f"URL no permitida: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        final_url = r.geturl()
        if not is_allowed(final_url):
            raise ValueError(f"Redirección fuera de la lista permitida: {final_url}")
        content_type = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        with open(tmp, "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
    return content_type


def cmd_download(url: str, dest: str, fallback: str = "") -> int:
    for candidate_url in (url, fallback):
        if candidate_url and not is_allowed(candidate_url):
            print(f"wallspic.py: URL no permitida: {candidate_url}", file=sys.stderr)
            return 2
    dest_path = Path(dest).expanduser()
    existing = existing_final(dest_path)
    if existing:
        print(existing)
        return 0
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    # Candidates: the crop, its .png twin (some crops are PNG-only even
    # though the derived name says .jpg), then the preview fallback.
    candidates = []
    if url:
        candidates.append(url)
        if url.lower().endswith(".jpg"):
            candidates.append(url[:-4] + ".png")
    if fallback:
        candidates.append(fallback)

    tmp = dest_path.with_suffix(dest_path.suffix + ".part")
    try:
        for candidate in candidates:
            for attempt in range(3):
                try:
                    content_type = download_once(candidate, tmp)
                    ext = CONTENT_TYPE_EXTS.get(content_type, dest_path.suffix or ".jpg")
                    final = dest_path.with_suffix(ext)
                    tmp.replace(final)
                    print(final)
                    return 0
                except urllib.error.HTTPError as e:
                    print(f"wallspic.py: {candidate} -> HTTP {e.code}", file=sys.stderr)
                    break  # 4xx is deterministic: next candidate, no retry
                except (urllib.error.URLError, TimeoutError, OSError,
                        http.client.HTTPException, ValueError) as e:
                    print(f"wallspic.py: intento {attempt + 1} falló: {e}", file=sys.stderr)
                    tmp.unlink(missing_ok=True)
                    if attempt < 2:
                        time.sleep(1 + attempt * 2)
        return 1
    finally:
        tmp.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("--page", type=int, default=1)
    p_list.add_argument("--query", default="")
    p_list.add_argument("--color", default="")
    p_dl = sub.add_parser("download")
    p_dl.add_argument("url")
    p_dl.add_argument("dest")
    p_dl.add_argument("fallback", nargs="?", default="")
    args = parser.parse_args()
    if args.cmd == "list":
        return cmd_list(args.page, args.query, args.color)
    return cmd_download(args.url, args.dest, args.fallback)


if __name__ == "__main__":
    raise SystemExit(main())
