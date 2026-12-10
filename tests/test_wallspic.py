import contextlib
import importlib.util
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (
    REPO_ROOT
    / "config"
    / "quickshell"
    / "Modules"
    / "WallpaperSelector"
    / "scripts"
    / "wallspic.py"
)

spec = importlib.util.spec_from_file_location("wallspic", SCRIPT)
wallspic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wallspic)

THUMB = (
    "https://img1.wallspic.com/previews/7/2/8/1/8/181827/"
    "181827-christmas_tree-christmas_ornament-550x310.jpg"
)
CROP = (
    "https://img1.wallspic.com/crops/7/2/8/1/8/181827/"
    "181827-christmas_tree-christmas_ornament-3840x2160.jpg"
)
SEARCH_THUMB = (
    "https://img1.wallspic.com/previews/8/1/9/7/6/167918/"
    "167918-anime_landscape-painting-art-500x.jpg"
)

GALLERY_HTML = (
    '<script>window.mainAdaptiveGallery = {"list":[{"id":181827,'
    '"original":{"link":"https://wallspic.com/image/181827-x/3840x2160",'
    '"width":6192,"height":8256},'
    f'"thumbnail":{{"link":"{THUMB}","width":550,"height":310}},'
    '"color_css":"#181911",'
    '"labels":{"href_title":"christmas tree, christmas ornament, tree",'
    '"title":"Image christmas tree"}}],'
    '"resolution":{"resolution":"3840x2160"}};</script>'
)


class FakeResponse:
    """Minimal urlopen() response: read()/headers/geturl()/context manager."""

    def __init__(self, body=b"img", content_type="image/jpeg", url=CROP):
        self._body = body
        self.headers = {"Content-Type": content_type}
        self._url = url

    def read(self, n=-1):
        if n is None or n < 0:
            data, self._body = self._body, b""
            return data
        data, self._body = self._body[:n], self._body[n:]
        return data

    def geturl(self):
        return self._url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class AlbumUrlTests(unittest.TestCase):
    def test_album_page_one_has_no_query_string(self):
        self.assertEqual(wallspic.album_url(1), "https://wallspic.com/album/3840x2160")

    def test_album_page_two(self):
        self.assertEqual(wallspic.album_url(2), "https://wallspic.com/album/3840x2160?page=2")

    def test_search_quotes_query(self):
        self.assertIn("/search/red%20fox", wallspic.album_url(1, "red fox"))

    def test_search_page(self):
        self.assertTrue(wallspic.album_url(3, "nature").endswith("/search/nature?page=3"))


class DerivedCropTests(unittest.TestCase):
    def test_album_thumb_derivation(self):
        self.assertEqual(wallspic.derived_crop(THUMB), CROP)

    def test_search_thumb_without_height_derivation(self):
        self.assertTrue(wallspic.derived_crop(SEARCH_THUMB).endswith("-3840x2160.jpg"))
        self.assertIn("/crops/", wallspic.derived_crop(SEARCH_THUMB))

    def test_empty_thumb(self):
        self.assertEqual(wallspic.derived_crop(""), "")


class ParseGalleryTests(unittest.TestCase):
    def test_parses_items(self):
        items = wallspic.parse_gallery(GALLERY_HTML)
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["id"], 181827)
        self.assertEqual(item["title"], "christmas tree")
        self.assertEqual(item["crop"], CROP)
        self.assertEqual(item["width"], 6192)

    def test_missing_gallery_returns_empty(self):
        self.assertEqual(wallspic.parse_gallery("<html></html>"), [])

    def test_empty_list_returns_empty(self):
        html = '<script>window.mainAdaptiveGallery = {"list":[]};</script>'
        self.assertEqual(wallspic.parse_gallery(html), [])


class ItemsToLinesTests(unittest.TestCase):
    def test_seven_fields(self):
        lines = wallspic.items_to_lines(wallspic.parse_gallery(GALLERY_HTML))
        fields = lines[0].split("\t")
        self.assertEqual(len(fields), 7)
        self.assertEqual(fields[0], "christmas tree")
        self.assertEqual(fields[1], THUMB)
        self.assertEqual(fields[2], CROP)
        self.assertEqual(fields[3], "wallspic-181827-3840x2160.jpg")
        self.assertEqual(fields[5], "3840x2160")
        self.assertEqual(fields[6], THUMB)


class DownloadTests(unittest.TestCase):
    def test_disallowed_url_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            dest = str(Path(td) / "x.jpg")
            with contextlib.redirect_stderr(io.StringIO()):
                code = wallspic.cmd_download("https://evil.example/x.jpg", dest)
            self.assertEqual(code, 2)

    def test_success_prints_final_path(self):
        with tempfile.TemporaryDirectory() as td:
            dest = str(Path(td) / "x.jpg")

            def fake_urlopen(req, timeout=None):
                return FakeResponse(url=CROP)

            out = io.StringIO()
            with mock.patch.object(wallspic.urllib.request, "urlopen", fake_urlopen):
                with contextlib.redirect_stdout(out):
                    code = wallspic.cmd_download(CROP, dest)
            self.assertEqual(code, 0)
            self.assertEqual(out.getvalue().strip(), dest)
            self.assertTrue(Path(dest).is_file())

    def test_jpg_404_retries_png(self):
        seen = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            seen.append(url)
            if url.endswith(".jpg"):
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            return FakeResponse(url=url, content_type="image/png")

        with tempfile.TemporaryDirectory() as td:
            dest = str(Path(td) / "x.jpg")
            out = io.StringIO()
            with mock.patch.object(wallspic.urllib.request, "urlopen", fake_urlopen):
                with contextlib.redirect_stdout(out), \
                        contextlib.redirect_stderr(io.StringIO()):
                    code = wallspic.cmd_download(CROP, dest)
            self.assertEqual(code, 0)
            self.assertTrue(out.getvalue().strip().endswith(".png"))
            self.assertEqual(len(seen), 2)

    def test_existing_file_skips_fetch(self):
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "x.jpg"
            dest.write_bytes(b"already here")

            def boom(req, timeout=None):  # pragma: no cover - must not run
                raise AssertionError("urlopen must not be called")

            out = io.StringIO()
            with mock.patch.object(wallspic.urllib.request, "urlopen", boom):
                with contextlib.redirect_stdout(out):
                    code = wallspic.cmd_download(CROP, str(dest))
            self.assertEqual(code, 0)
            self.assertEqual(out.getvalue().strip(), str(dest))


def gallery_html(colors):
    items = ",".join(
        '{"id":%d,"original":{"link":"https://wallspic.com/image/%d-x",'
        '"width":3840,"height":2160},'
        '"thumbnail":{"link":"https://img1.wallspic.com/previews/%d-%d-550x310.jpg"},'
        '"color_css":"%s","labels":{"href_title":"tag %d"}}'
        % (i, i, i, i, color, i)
        for i, color in enumerate(colors, start=1)
    )
    return f'<script>window.mainAdaptiveGallery = {{"list":[{items}]}};</script>'


class ColorMatchTests(unittest.TestCase):
    def test_close_color_matches(self):
        self.assertTrue(wallspic.matches_color("#cc1111", "cc0000"))

    def test_distant_color_does_not_match(self):
        self.assertFalse(wallspic.matches_color("#0066cc", "cc0000"))

    def test_invalid_hex_never_matches(self):
        self.assertFalse(wallspic.matches_color("#cc0000", "nope"))
        self.assertFalse(wallspic.matches_color("", "cc0000"))

    def test_scan_pages_windows(self):
        self.assertEqual(wallspic.scan_pages(1), [1, 2, 3])
        self.assertEqual(wallspic.scan_pages(2), [4, 5, 6])


class CmdListColorTests(unittest.TestCase):
    def test_scans_ahead_until_matches_found(self):
        def fake_fetch(url, timeout=20):
            if "page=2" in url:
                return gallery_html(["#cc0000", "#0000cc"])
            return gallery_html(["#0000cc", "#00cc00"])

        out = io.StringIO()
        with mock.patch.object(wallspic, "fetch_html", fake_fetch):
            with contextlib.redirect_stdout(out):
                code = wallspic.cmd_list(1, "", "cc0000")
        self.assertEqual(code, 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "#next\t2")
        # Only the red item from source page 2 matches.
        self.assertEqual(len(lines), 2)


if __name__ == "__main__":
    unittest.main()
