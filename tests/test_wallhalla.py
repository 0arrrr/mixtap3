import contextlib
import importlib.util
import io
import unittest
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
    / "wallhalla.py"
)

spec = importlib.util.spec_from_file_location("wallhalla", SCRIPT)
wallhalla = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wallhalla)

LINES = [
    "Stormbound Peaks\tp1\td1\tN071-x-3840w.webp\tstormbound peaks mountains snow\t3840x2160\tp1",
    "Leviathan Below\tp2\td2\tN089-y-2560w.webp\tleviathan underwater sea dragon\t2600x1466\tp2",
    "Mountain Lake\tp3\td3\tN090-z-3840w.webp\tmountain lake calm water\t3840x2160\tp3",
]


class FilterLinesTests(unittest.TestCase):
    def test_empty_query_keeps_all(self):
        self.assertEqual(wallhalla.filter_lines(LINES, ""), LINES)

    def test_single_token(self):
        kept = wallhalla.filter_lines(LINES, "mountains")
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0].startswith("Stormbound"))

    def test_multiple_tokens_must_all_match(self):
        kept = wallhalla.filter_lines(LINES, "mountain lake")
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0].startswith("Mountain Lake"))

    def test_no_match_returns_empty(self):
        self.assertEqual(wallhalla.filter_lines(LINES, "zzzz"), [])


class CmdListTests(unittest.TestCase):
    def test_meta_line_first_and_filtered(self):
        out = io.StringIO()
        with mock.patch.object(wallhalla, "remote_lines", return_value=LINES):
            with contextlib.redirect_stdout(out):
                code = wallhalla.cmd_list("best", 1, "mountains")
        self.assertEqual(code, 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(lines[0], "#next\t0")
        self.assertEqual(len(lines), 2)

    def test_page_two_prints_only_meta(self):
        out = io.StringIO()
        with mock.patch.object(wallhalla, "remote_lines", return_value=LINES):
            with contextlib.redirect_stdout(out):
                code = wallhalla.cmd_list("best", 2, "")
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().splitlines(), ["#next\t0"])


class DownloadValidationTests(unittest.TestCase):
    def test_disallowed_fallback_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code = wallhalla.cmd_download(
                "https://wallhalla.com/storage/x.webp",
                "/tmp/never-written.jpg",
                "https://evil.example/x.webp",
            )
        self.assertEqual(code, 2)


class ColorFilterTests(unittest.TestCase):
    def test_matches_palette_either_colour(self):
        self.assertTrue(wallhalla.matches_palette({"c1": "#00ff00", "c2": "#cc1111"}, "cc0000"))
        self.assertFalse(wallhalla.matches_palette({"c1": "#00ff00", "c2": "#0066cc"}, "cc0000"))
        self.assertFalse(wallhalla.matches_palette(None, "cc0000"))

    def test_remote_lines_filters_by_colour(self):
        def item(no, title, c1):
            return {
                "no": no,
                "title": title,
                "category": "Nature",
                "tags": [],
                "width": 3840,
                "height": 2160,
                "palette": {"c1": c1, "c2": "#000000"},
                "images": {
                    "base": f"/storage/w/{no}/",
                    "widths": [800, 3840],
                    "formats": ["webp"],
                },
            }

        payload = {
            "items": [item(1, "Red One", "#cc1111"), item(2, "Blue Two", "#0066cc")],
            "nextCursor": None,
        }
        with mock.patch.object(wallhalla, "fetch_json", return_value=payload):
            lines = wallhalla.remote_lines("best", "cc0000")
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("Red One"))


if __name__ == "__main__":
    unittest.main()
