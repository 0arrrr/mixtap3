#!/usr/bin/env python3
"""Fuente Wallcrad para el WallpaperSelector.

Subcomandos (se llaman desde QML con un array de argumentos, nunca con una
cadena de shell):

  list --page N [--query TEXTO] [--color HEX]
      Consulta la API de navegación de Wallcrad y escribe como primera línea
      una meta `#next\\t<siguiente página o 0>`; después, una línea TSV por
      wallpaper con 7 campos:
        title \\t thumb \\t download_url \\t dest_filename \\t search_text \\t res_label \\t preview_url
      title es solo la categoría (QML añade la resolución), thumb es una ruta
      local file:// a una miniatura JPEG cacheada (Qt no decodifica AVIF) y
      preview_url se usa como respaldo de descarga cuando la original queda
      bloqueada por el challenge de Turnstile.

      Si la petición falla en la página 1 se cae a ~/Pictures/Wallpapers
      (preview local en file:// y download como ruta plana). Una búsqueda sin
      resultados es un resultado vacío, no un fallo: solo se escribe la meta.

  download <url> <dest> [fallback_url]
      Descarga <url> en <dest> (omite el trabajo si ya existe el destino o
      una variante con otra extensión conocida). Solo se aceptan URLs de
      wallcrad.com/api/download/ y de cdn.wallcrad.com/previews/. Un AVIF se
      transcodifica a JPEG con ImageMagick para que Qt pueda mostrarlo; si no
      hay `magick` o falla, se conserva el .avif. La ruta final se imprime en
      stdout para que QML aplique el archivo correcto. Si la descarga original
      falla (por ejemplo, HTTP 403) se intenta <fallback_url>.
"""
import argparse
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = "https://wallcrad.com"
LIST_URL = f"{BASE}/api/rpc/wallpaper/list"
ALLOWED_PREFIXES = (
    "https://wallcrad.com/api/download/",
    "https://cdn.wallcrad.com/previews/",
)
THUMB_PREFIX = "https://cdn.wallcrad.com/thumbs/"
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126 Safari/537.36")
LOCAL_DIR = Path.home() / "Pictures" / "Wallpapers"
THUMB_CACHE_DIR = Path.home() / ".cache" / "quickshell" / "wallcrad-thumbs"
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}

# Valores del enum `colors` de la API (hex sin #). Es una lista cerrada:
# cualquier otro color lo rechaza la validación del servidor.
COLORS = [
    "333399", "336600", "424153", "660000", "663300", "663399", "666600",
    "669900", "990000", "993399", "996633", "999900", "999999", "cc0000",
    "cc3333", "ea4c88", "0066cc", "0099cc", "66cccc", "77cc33", "cccc33",
    "ffff00", "ffcc33", "ff9900", "ff6600", "cc6633", "000000", "cccccc",
    "ffffff",
]

# Content-Type -> extensión final. Un AVIF acaba en .jpg cuando se puede
# transcodificar (el caso normal); si no, download_once usa .avif.
EXTENSIONS = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/avif": ".jpg",
}


def normalise_color(color: str) -> str:
    """Normaliza un color (#660000 -> 660000) y valida que exista en el enum."""
    value = (color or "").strip().lstrip("#").lower()
    if value not in COLORS:
        raise ValueError(f"color no permitido: {color}")
    return value


def safe_id(value: str) -> str:
    """Sanea un id del servidor para usarlo en nombres de archivo."""
    return re.sub(r"[^A-Za-z0-9_-]", "-", str(value or ""))


def final_extension_for(content_type: str) -> str:
    """Extensión final para un Content-Type ('' si no se reconoce)."""
    key = (content_type or "").split(";")[0].strip().lower()
    return EXTENSIONS.get(key, "")


def build_payload(page: int, query: str = "", color: str = "") -> dict:
    """Construye el cuerpo JSON que espera la API de navegación."""
    inner = {
        "categories": ["general"],
        "purity": ["sfw"],
        "resolutions": ["3840x2160"],
        "animated": False,
        "page": int(page),
    }
    text = (query or "").strip()
    if text:
        inner["q"] = text
    if color:
        inner["colors"] = normalise_color(color)
    return {"json": inner}


def clean(field: str) -> str:
    return re.sub(r"[\t\r\n]", " ", str(field)).strip()


def dimension(value) -> int:
    """Convierte width/height a int aunque la API mande una cadena rara."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def items_to_lines(items: list, thumb_resolver=None) -> list[str]:
    """Convierte los items de la API en líneas TSV de 7 campos.

    `thumb_resolver` recibe el item y devuelve la ruta a usar como miniatura;
    por defecto se queda con el thumbUrl remoto (útil para tests offline).
    """
    resolver = thumb_resolver or (lambda item: item.get("thumbUrl") or "")
    lines = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        width = dimension(it.get("width"))
        height = dimension(it.get("height"))
        category = it.get("category") or "general"
        wallpaper_id = safe_id(it.get("id") or "")
        res_label = f"{width}x{height}"
        # QML ya añade " · resolución"; el título es solo la categoría.
        title = category
        thumb = resolver(it)
        download = it.get("url") or ""
        preview = it.get("previewUrl") or ""
        # Los caminos realistas acaban en JPEG (original o transcodificado).
        # safe_id por si la resolución llegase con caracteres raros.
        dest_name = f"wallcrad-{wallpaper_id}-{safe_id(res_label)}.jpg"
        colors = it.get("colors") or []
        search = " ".join([
            str(category),
            str(it.get("purity") or ""),
            str(it.get("id") or ""),
            res_label,
            " ".join(str(c) for c in colors),
        ]).lower()
        lines.append("\t".join(clean(x) for x in
                               [title, thumb, download, dest_name, search,
                                res_label, preview]))
    return lines


def fetch_page(page: int, query: str = "", color: str = "", timeout: int = 20) -> dict:
    """Hace el POST a la API y devuelve el objeto `json` de la respuesta."""
    body = json.dumps(build_payload(page, query, color)).encode("utf-8")
    req = urllib.request.Request(
        LIST_URL, data=body, method="POST",
        headers={"Content-Type": "application/json",
                 "Accept": "application/json",
                 "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.load(r)
    return data.get("json") or {}


def local_lines() -> list[str]:
    lines = []
    if LOCAL_DIR.is_dir():
        for p in sorted(LOCAL_DIR.rglob("*")):
            if p.is_file() and p.suffix.lower() in IMG_EXTS:
                lines.append("\t".join(clean(x) for x in
                                       [p.name, f"file://{p}", str(p), p.name,
                                        p.name.lower(), "local", ""]))
    return lines


def ensure_thumb(item: dict, cache_dir=None) -> str:
    """Devuelve file:// de una miniatura JPEG cacheada, o el thumbUrl remoto.

    Qt no trae plugin AVIF, así que la miniatura descargada se convierte con
    ImageMagick. Cualquier fallo degrada al thumbUrl original. Solo se
    descargan URLs del CDN de thumbs de Wallcrad.
    """
    thumb_url = (item or {}).get("thumbUrl") or ""
    if not thumb_url:
        return ""
    if not thumb_url.startswith(THUMB_PREFIX):
        return thumb_url
    cache = Path(cache_dir) if cache_dir is not None else THUMB_CACHE_DIR
    name = safe_id((item or {}).get("id") or "")
    final = cache / f"{name}.jpg"
    if final.is_file() and final.stat().st_size > 0:
        return f"file://{final}"
    # Nombres únicos por proceso: dos instancias no pisan el temporal.
    raw = cache / f"{name}.part{os.getpid()}"
    converted = cache / f"{name}.part{os.getpid()}.jpg"
    try:
        cache.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(thumb_url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            with open(raw, "wb") as f:
                while chunk := r.read(1 << 16):
                    f.write(chunk)
        magick = shutil.which("magick")
        if not magick:
            raise RuntimeError("magick no disponible")
        proc = subprocess.run([magick, str(raw), "-resize", "450x",
                               "-quality", "82", str(converted)],
                              check=False, capture_output=True, timeout=120)
        if proc.returncode != 0 or not converted.is_file() \
                or converted.stat().st_size == 0:
            raise RuntimeError("magick falló")
        converted.replace(final)
        return f"file://{final}"
    except Exception:  # noqa: BLE001 - degradar a la URL remota es el objetivo
        return thumb_url
    finally:
        raw.unlink(missing_ok=True)
        converted.unlink(missing_ok=True)


def resolve_thumbs(items: list) -> dict:
    """Resuelve las miniaturas de una página en paralelo (4 hilos)."""
    resolved = {}
    valid = [it for it in items or [] if isinstance(it, dict)]
    if not valid:
        return resolved
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(ensure_thumb, valid))
    for it, result in zip(valid, results):
        resolved[it.get("thumbUrl") or ""] = result
    return resolved


def cmd_list(page: int, query: str, color: str) -> int:
    if page < 1:
        print(f"wallcrad.py: página no válida: {page}", file=sys.stderr)
        return 2
    if color:
        try:
            normalise_color(color)
        except ValueError as e:
            print(f"wallcrad.py: {e}", file=sys.stderr)
            return 2
    try:
        data = fetch_page(page, query, color)
    except Exception as e:  # noqa: BLE001 - el fallback local es el objetivo
        print(f"wallcrad.py: API no disponible ({e})", file=sys.stderr)
        print("#next\t0")
        if page == 1:
            lines = local_lines()
            if lines:
                print("\n".join(lines))
        return 0

    try:
        next_page = int(data.get("nextPage") or 0)
    except (TypeError, ValueError):
        next_page = 0
    print(f"#next\t{next_page}")
    items = data.get("items") or []
    thumb_urls = resolve_thumbs(items)

    def thumb_resolver(it):
        url = (it or {}).get("thumbUrl") or ""
        return thumb_urls.get(url, url)

    lines = items_to_lines(items, thumb_resolver)
    if lines:
        print("\n".join(lines))
    return 0


def is_allowed(url: str) -> bool:
    return any(url.startswith(prefix) for prefix in ALLOWED_PREFIXES)


def existing_final(dest_path: Path) -> Path | None:
    """Busca un destino ya descargado, con la extensión original o cambiada."""
    candidates = [dest_path]
    for ext in (".jpg", ".png", ".webp", ".avif"):
        candidates.append(dest_path.with_suffix(ext))
    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def transcode_avif(src: Path, dest: Path) -> bool:
    """Convierte un AVIF a JPEG; False si magick no está o falla."""
    magick = shutil.which("magick")
    if not magick:
        return False
    try:
        proc = subprocess.run([magick, str(src), "-quality", "92", str(dest)],
                              check=False, capture_output=True, timeout=120)
        if proc.returncode != 0 or not dest.is_file() or dest.stat().st_size == 0:
            raise RuntimeError("magick falló")
        return True
    except (OSError, subprocess.SubprocessError, RuntimeError):
        dest.unlink(missing_ok=True)
        return False


def download_once(url: str, dest_path: Path) -> Path | None:
    """Intenta descargar con reintentos y devuelve la ruta final o None."""
    tmp = dest_path.with_suffix(dest_path.suffix + ".part")
    try:
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=120) as r:
                    # Un redirect fuera de la allow-list es un fallo de descarga.
                    if not is_allowed(r.geturl()):
                        print(f"wallcrad.py: redirección no permitida: {r.geturl()}",
                              file=sys.stderr)
                        return None
                    content_type = (r.headers.get("Content-Type") or "")
                    content_type = content_type.split(";")[0].strip().lower()
                    with open(tmp, "wb") as f:
                        while chunk := r.read(1 << 16):
                            f.write(chunk)
                if content_type == "image/avif":
                    jpeg = dest_path.with_suffix(".jpg")
                    if transcode_avif(tmp, jpeg):
                        return jpeg
                    final_path = dest_path.with_suffix(".avif")
                    tmp.replace(final_path)
                    return final_path
                ext = final_extension_for(content_type)
                final_path = dest_path.with_suffix(ext) if ext else dest_path
                tmp.replace(final_path)
                return final_path
            except urllib.error.HTTPError as e:
                print(f"wallcrad.py: intento {attempt + 1} falló: {e}", file=sys.stderr)
                # Un 4xx (403 de Turnstile, 404...) no se arregla reintentando.
                if 400 <= e.code < 500:
                    break
            except (urllib.error.URLError, TimeoutError, OSError,
                    http.client.HTTPException) as e:
                print(f"wallcrad.py: intento {attempt + 1} falló: {e}", file=sys.stderr)
            time.sleep(1 + attempt * 2)
        return None
    finally:
        # Limpia el temporal si sigue ahí (fallo, 4xx o excepción a mitad).
        tmp.unlink(missing_ok=True)


def cmd_download(url: str, dest: str, fallback: str = "") -> int:
    if not is_allowed(url):
        print(f"wallcrad.py: URL no permitida: {url}", file=sys.stderr)
        return 2
    if fallback and not is_allowed(fallback):
        print(f"wallcrad.py: URL de respaldo no permitida: {fallback}", file=sys.stderr)
        return 2
    dest_path = Path(dest).expanduser()
    existing = existing_final(dest_path)
    if existing:
        print(existing)
        return 0
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    final_path = download_once(url, dest_path)
    if final_path is None and fallback:
        final_path = download_once(fallback, dest_path)
    if final_path is None:
        return 1
    print(final_path)
    return 0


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
