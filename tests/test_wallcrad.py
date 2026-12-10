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
    / "wallcrad.py"
)

spec = importlib.util.spec_from_file_location("wallcrad", SCRIPT)
wallcrad = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wallcrad)

ITEM = {
    "id": "ecb16n",
    "url": "https://wallcrad.com/api/download/ecb16n",
    "previewUrl": "https://cdn.wallcrad.com/previews/ecb16n-mxhg443f.avif",
    "thumbUrl": "https://cdn.wallcrad.com/thumbs/ecb16n-mxhg443f.avif",
    "width": 3840,
    "height": 2160,
    "png": False,
    "category": "general",
    "purity": "sfw",
    "colors": ["424153", "999999"],
    "animated": False,
}

DOWNLOAD_URL = "https://wallcrad.com/api/download/ecb16n"
FALLBACK_URL = "https://cdn.wallcrad.com/previews/ecb16n-mxhg443f.avif"


class FakeResponse:
    """Minimal urlopen() response: read()/headers/geturl()/context manager."""

    def __init__(self, body=b"", content_type="image/jpeg", url=DOWNLOAD_URL,
                 read_error=None):
        self._body = body
        self._read_error = read_error
        self.headers = {"Content-Type": content_type}
        self._url = url

    def read(self, n=-1):
        if self._read_error is not None:
            raise self._read_error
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


def run_cmd_list(page=1, query="", color=""):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = wallcrad.cmd_list(page, query, color)
    return code, out.getvalue(), err.getvalue()


def run_cmd_download(url, dest, fallback=""):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = wallcrad.cmd_download(url, str(dest), fallback)
    return code, out.getvalue(), err.getvalue()


def fake_magick_run(cmd, **kwargs):
    """Simulates magick writing its output file."""
    Path(cmd[-1]).write_bytes(b"converted-jpeg")
    return mock.Mock(returncode=0)


class BuildPayloadTests(unittest.TestCase):
    def test_base_payload(self):
        payload = wallcrad.build_payload(1)

        self.assertEqual(set(payload), {"json"})
        inner = payload["json"]
        self.assertEqual(inner["categories"], ["general"])
        self.assertEqual(inner["purity"], ["sfw"])
        self.assertEqual(inner["resolutions"], ["3840x2160"])
        self.assertIs(inner["animated"], False)
        self.assertEqual(inner["page"], 1)
        self.assertNotIn("colors", inner)
        self.assertNotIn("q", inner)

    def test_payload_with_colour_and_query(self):
        inner = wallcrad.build_payload(2, "  airplane ", "#660000")["json"]

        self.assertEqual(inner["page"], 2)
        self.assertEqual(inner["q"], "airplane")
        self.assertEqual(inner["colors"], "660000")

    def test_colour_is_normalised(self):
        self.assertEqual(wallcrad.normalise_color("#660000"), "660000")
        self.assertEqual(wallcrad.normalise_color("660000"), "660000")
        self.assertEqual(wallcrad.normalise_color(" CC0000 "), "cc0000")

    def test_invalid_colour_is_rejected(self):
        with self.assertRaises(ValueError):
            wallcrad.build_payload(1, color="#123456")


class ItemsToLinesTests(unittest.TestCase):
    def test_seven_tsv_fields(self):
        lines = wallcrad.items_to_lines([ITEM])

        self.assertEqual(len(lines), 1)
        f = lines[0].split("\t")
        self.assertEqual(len(f), 7)
        self.assertEqual(f[0], "general")
        self.assertEqual(f[1], ITEM["thumbUrl"])
        self.assertEqual(f[2], ITEM["url"])
        self.assertEqual(f[3], "wallcrad-ecb16n-3840x2160.jpg")
        self.assertIn("ecb16n", f[4])
        self.assertIn("424153", f[4])
        self.assertEqual(f[5], "3840x2160")
        self.assertEqual(f[6], ITEM["previewUrl"])

    def test_title_is_category_only(self):
        f = wallcrad.items_to_lines([ITEM])[0].split("\t")

        self.assertEqual(f[0], "general")
        self.assertNotIn("3840x2160", f[0])

    def test_dest_filename_is_always_jpg(self):
        f = wallcrad.items_to_lines([dict(ITEM, png=True)])[0].split("\t")

        self.assertTrue(f[3].endswith(".jpg"))

    def test_thumb_resolver_overrides_the_remote_url(self):
        line = wallcrad.items_to_lines(
            [ITEM], lambda item: "file:///cache/ecb16n.jpg"
        )[0]

        self.assertEqual(line.split("\t")[1], "file:///cache/ecb16n.jpg")

    def test_res_label_is_sanitised_in_dest_filename(self):
        bad = dict(ITEM, width="../../foo", height=2160)
        f = wallcrad.items_to_lines([bad])[0].split("\t")

        self.assertEqual(f[5], "0x2160")
        self.assertNotIn("/", f[3])
        self.assertNotIn("..", f[3])

    def test_items_to_lines_does_not_emit_the_meta_line(self):
        lines = wallcrad.items_to_lines([ITEM, dict(ITEM, id="other")])

        self.assertEqual(len(lines), 2)
        self.assertFalse(any(line.startswith("#next") for line in lines))


class SafeIdTests(unittest.TestCase):
    def test_safe_id_strips_path_characters(self):
        value = wallcrad.safe_id("../../etc/passwd")

        self.assertNotIn("/", value)
        self.assertNotIn("..", value)

    def test_safe_id_is_used_in_dest_filename(self):
        line = wallcrad.items_to_lines(
            [dict(ITEM, id="../../evil")]
        )[0]

        self.assertNotIn("/", line.split("\t")[3])
        self.assertNotIn("..", line.split("\t")[3])


class ThumbTests(unittest.TestCase):
    def test_rejects_non_wallcrad_thumb_url_without_fetching(self):
        item = {"id": "x", "thumbUrl": "https://evil.example/x.avif"}
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(wallcrad.urllib.request, "urlopen") as urlopen:
                result = wallcrad.ensure_thumb(item, cache_dir=tmp)

        urlopen.assert_not_called()
        self.assertEqual(result, "https://evil.example/x.avif")


class CmdListTests(unittest.TestCase):
    def test_empty_page_one_is_an_empty_result_not_a_local_fallback(self):
        with mock.patch.object(
            wallcrad, "fetch_page", return_value={"items": [], "nextPage": None}
        ), mock.patch.object(wallcrad, "local_lines") as local:
            code, out, _ = run_cmd_list(page=1)

        local.assert_not_called()
        self.assertEqual(code, 0)
        self.assertEqual(out, "#next\t0\n")

    def test_empty_append_page_prints_only_the_meta_line(self):
        with mock.patch.object(
            wallcrad, "fetch_page", return_value={"items": [], "nextPage": None}
        ), mock.patch.object(wallcrad, "local_lines") as local:
            code, out, _ = run_cmd_list(page=2)

        local.assert_not_called()
        self.assertEqual(code, 0)
        self.assertEqual(out, "#next\t0\n")

    def test_request_failure_on_page_one_falls_back_to_local_files(self):
        with mock.patch.object(
            wallcrad, "fetch_page", side_effect=OSError("sin red")
        ), mock.patch.object(
            wallcrad, "local_lines", return_value=["local\tfile:///w.jpg\t/w.jpg\tw.jpg\tw.jpg\tlocal\t"]
        ) as local:
            code, out, err = run_cmd_list(page=1)

        local.assert_called_once()
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0], "#next\t0")
        self.assertIn("local\tfile:///w.jpg", out)
        self.assertIn("API no disponible", err)

    def test_request_failure_on_append_page_does_not_dump_local_files(self):
        with mock.patch.object(
            wallcrad, "fetch_page", side_effect=OSError("sin red")
        ), mock.patch.object(wallcrad, "local_lines") as local:
            code, out, _ = run_cmd_list(page=3)

        local.assert_not_called()
        self.assertEqual(code, 0)
        self.assertEqual(out, "#next\t0\n")

    def test_invalid_colour_exits_two_without_stdout(self):
        # Validation happens before the POST: urlopen is never reached.
        with mock.patch.object(wallcrad.urllib.request, "urlopen") as urlopen:
            code, out, err = run_cmd_list(page=1, color="#123456")

        urlopen.assert_not_called()
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("color no permitido", err)


class FinalExtensionTests(unittest.TestCase):
    def test_known_content_types(self):
        self.assertEqual(wallcrad.final_extension_for("image/jpeg"), ".jpg")
        self.assertEqual(wallcrad.final_extension_for("image/png"), ".png")
        self.assertEqual(wallcrad.final_extension_for("image/webp"), ".webp")
        self.assertEqual(wallcrad.final_extension_for("image/avif"), ".jpg")

    def test_unknown_content_type(self):
        self.assertEqual(wallcrad.final_extension_for("application/octet-stream"), "")


class DownloadTests(unittest.TestCase):
    def test_jpeg_download_prints_the_jpg_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            response = FakeResponse(b"jpeg-bytes", "image/jpeg")
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen", return_value=response
            ):
                code, out, _ = run_cmd_download(DOWNLOAD_URL, dest)

            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), str(dest))
            self.assertEqual(dest.read_bytes(), b"jpeg-bytes")

    def test_avif_is_transcoded_to_jpg_when_magick_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            response = FakeResponse(b"avif-bytes", "image/avif")
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen", return_value=response
            ), mock.patch.object(
                wallcrad.shutil, "which", return_value="/usr/bin/magick"
            ), mock.patch.object(
                wallcrad.subprocess, "run", side_effect=fake_magick_run
            ) as run:
                code, out, _ = run_cmd_download(DOWNLOAD_URL, dest)

            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), str(dest))
            self.assertEqual(dest.read_bytes(), b"converted-jpeg")
            args = run.call_args.args[0]
            self.assertEqual(args[0], "/usr/bin/magick")
            self.assertIn("-quality", args)

    def test_403_falls_back_to_the_preview_url(self):
        error = urllib.error.HTTPError(DOWNLOAD_URL, 403, "Forbidden", None, None)
        fallback = FakeResponse(b"avif-bytes", "image/avif", FALLBACK_URL)
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen", side_effect=[error, fallback]
            ), mock.patch.object(
                wallcrad.shutil, "which", return_value="/usr/bin/magick"
            ), mock.patch.object(
                wallcrad.subprocess, "run", side_effect=fake_magick_run
            ):
                code, out, err = run_cmd_download(DOWNLOAD_URL, dest, FALLBACK_URL)

            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), str(dest))
            self.assertIn("403", err)
            self.assertEqual(dest.read_bytes(), b"converted-jpeg")

    def test_existing_final_skips_the_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            dest.write_bytes(b"already-there")
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen"
            ) as urlopen:
                code, out, _ = run_cmd_download(DOWNLOAD_URL, dest)

            urlopen.assert_not_called()
            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), str(dest))

    def test_existing_final_finds_a_swapped_extension(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            swapped = dest.with_suffix(".avif")
            swapped.write_bytes(b"legacy-avif")
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen"
            ) as urlopen:
                code, out, _ = run_cmd_download(DOWNLOAD_URL, dest)

            urlopen.assert_not_called()
            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), str(swapped))

    def test_zero_byte_dest_falls_through_to_the_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            dest.write_bytes(b"")
            self.assertIsNone(wallcrad.existing_final(dest))
            response = FakeResponse(b"jpeg-bytes", "image/jpeg")
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen", return_value=response
            ) as urlopen:
                code, out, _ = run_cmd_download(DOWNLOAD_URL, dest)

            urlopen.assert_called_once()
            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), str(dest))
            self.assertEqual(dest.read_bytes(), b"jpeg-bytes")

    def test_redirect_off_the_allow_list_is_a_failure(self):
        response = FakeResponse(b"data", "image/jpeg", "https://evil.example/x.jpg")
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen", return_value=response
            ):
                code, out, err = run_cmd_download(DOWNLOAD_URL, dest)

            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("redirección no permitida", err)
            self.assertFalse(dest.exists())

    def test_avif_keeps_avif_when_magick_is_missing(self):
        response = FakeResponse(b"avif-bytes", "image/avif")
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen", return_value=response
            ), mock.patch.object(wallcrad.shutil, "which", return_value=None):
                code, out, _ = run_cmd_download(DOWNLOAD_URL, dest)

            self.assertEqual(code, 0)
            self.assertEqual(out.strip(), str(dest.with_suffix(".avif")))
            self.assertEqual(dest.with_suffix(".avif").read_bytes(), b"avif-bytes")

    def test_mid_stream_reset_cleans_the_part_file(self):
        response = FakeResponse(read_error=ConnectionResetError("reset"))
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "wall.jpg"
            with mock.patch.object(
                wallcrad.urllib.request, "urlopen", return_value=response
            ), mock.patch.object(wallcrad.time, "sleep") as sleep:
                code, out, _ = run_cmd_download(DOWNLOAD_URL, dest)

            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertEqual(list(Path(tmp).glob("*.part")), [])
            self.assertEqual(sleep.call_count, 3)


class DownloadValidationTests(unittest.TestCase):
    def test_rejects_urls_outside_the_allowlist(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = wallcrad.cmd_download("https://example.com/x.jpg", "/tmp/x.jpg")

        self.assertEqual(code, 2)
        self.assertIn("URL no permitida", err.getvalue())

    def test_rejects_a_disallowed_fallback(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = wallcrad.cmd_download(
                DOWNLOAD_URL, "/tmp/x.jpg", "https://example.com/x.avif"
            )

        self.assertEqual(code, 2)
        self.assertIn("respaldo no permitida", err.getvalue())


if __name__ == "__main__":
    unittest.main()
