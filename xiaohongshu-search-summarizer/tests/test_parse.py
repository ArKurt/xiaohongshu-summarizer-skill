import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import parse  # noqa: E402


PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR"
    b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x04\x00\x00\x00\xb5\x1c\x0c\x02"
    b"\x00\x00\x00\x0bIDATx\xdac\xfc\xff\x1f\x00\x03\x03\x02\x00\xef\xbf\xa7\xdb"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class FakeResponse:
    def __init__(self, status_code=200, headers=None, chunks=None):
        self.status_code = status_code
        self.headers = headers or {}
        self._chunks = chunks or []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def iter_content(self, chunk_size=8192):
        yield from self._chunks


class ParseSecurityTests(unittest.TestCase):
    def test_safe_image_url_allows_xhs_subdomains(self):
        self.assertTrue(parse.is_safe_image_url("https://sns-webpic-qc.xhscdn.com/a.png"))
        self.assertTrue(parse.is_safe_image_url("https://www.xiaohongshu.com/a.png"))

    def test_safe_image_url_rejects_untrusted_or_non_https(self):
        self.assertFalse(parse.is_safe_image_url("http://sns-webpic-qc.xhscdn.com/a.png"))
        self.assertFalse(parse.is_safe_image_url("https://xhscdn.com.evil.test/a.png"))
        self.assertFalse(parse.is_safe_image_url("https://127.0.0.1/a.png"))

    @patch("parse.requests.get")
    def test_download_image_uses_real_png_extension(self, mock_get):
        mock_get.return_value = FakeResponse(
            headers={"Content-Type": "image/png", "Content-Length": str(len(PNG_BYTES))},
            chunks=[PNG_BYTES],
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            path = parse.download_image(
                "https://fe-platform.xhscdn.com/platform/test",
                os.path.join(temp_dir, "image"),
                {},
            )
            self.assertTrue(path.endswith(".png"))
            self.assertEqual(Path(path).read_bytes(), PNG_BYTES)

    @patch("parse.requests.get")
    def test_download_image_rejects_non_image_content_type(self, mock_get):
        mock_get.return_value = FakeResponse(
            headers={"Content-Type": "text/html"},
            chunks=[b"<html></html>"],
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(RuntimeError, "unexpected Content-Type"):
                parse.download_image(
                    "https://fe-platform.xhscdn.com/platform/test",
                    os.path.join(temp_dir, "image"),
                    {},
                )

    @patch("parse.requests.get")
    def test_download_image_allows_large_content_length_under_hard_limit(self, mock_get):
        mock_get.return_value = FakeResponse(
            headers={
                "Content-Type": "image/png",
                "Content-Length": str(parse.DEFAULT_IMAGE_BYTES + 1),
            },
            chunks=[PNG_BYTES],
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            path = parse.download_image(
                "https://fe-platform.xhscdn.com/platform/test",
                os.path.join(temp_dir, "image"),
                {},
            )
            self.assertTrue(path.endswith(".png"))

    @patch("parse.requests.get")
    def test_download_image_rejects_content_length_over_hard_limit(self, mock_get):
        mock_get.return_value = FakeResponse(
            headers={
                "Content-Type": "image/png",
                "Content-Length": str(parse.LARGE_IMAGE_BYTES + 1),
            },
            chunks=[PNG_BYTES],
        )

        with tempfile.TemporaryDirectory() as temp_dir:
            with self.assertRaisesRegex(RuntimeError, "image too large"):
                parse.download_image(
                    "https://fe-platform.xhscdn.com/platform/test",
                    os.path.join(temp_dir, "image"),
                    {},
                )


if __name__ == "__main__":
    unittest.main()
