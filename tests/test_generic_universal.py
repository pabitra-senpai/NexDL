"""Offline tests for the universal media-detection improvements in GenericIE."""

from __future__ import annotations

import unittest
from typing import Any

from nexdl.exceptions import ExtractorError
from nexdl.extractors.generic import GenericIE
from tests.fakes import FakeHttpClient


def _extract(html_text: str, url: str = "https://example.com/page") -> Any:
    return GenericIE(http=FakeHttpClient(text=html_text)).extract(url)


class UniversalDetectionTests(unittest.TestCase):
    def test_javascript_variable_mp4(self) -> None:
        page = """<html><body>
        <script>var videoUrl = "https://cdn.example.com/clip.mp4";</script>
        </body></html>"""
        info = _extract(page)
        self.assertTrue(any(f.url.endswith("clip.mp4") for f in info.formats))
        self.assertTrue(any(f.source == "generic:js" for f in info.formats))

    def test_inline_json_media_url(self) -> None:
        page = """<html><body>
        <script>window.__DATA__ = {"playbackUrl":"https://cdn.example.com/v.m3u8"};</script>
        </body></html>"""
        info = _extract(page)
        self.assertTrue(any("v.m3u8" in f.url for f in info.formats))

    def test_data_src_attribute(self) -> None:
        page = """<html><body>
        <video data-src="/media/movie.mkv"></video>
        </body></html>"""
        info = _extract(page)
        self.assertTrue(any(f.url.endswith("movie.mkv") for f in info.formats))

    def test_iframe_embed_detection(self) -> None:
        page = """<html><body>
        <iframe src="https://www.youtube.com/embed/abc123"></iframe>
        </body></html>"""
        info = _extract(page)
        self.assertEqual(info.embed_urls, ["https://www.youtube.com/embed/abc123"])

    def test_raw_url_fallback_mkv(self) -> None:
        page = """<html><body>
        <a href="https://cdn.example.com/video.mkv">Download</a>
        </body></html>"""
        info = _extract(page)
        self.assertTrue(any(f.url.endswith("video.mkv") for f in info.formats))

    def test_deduplication(self) -> None:
        page = """<html><head>
        <meta property="og:video" content="https://example.com/clip.mp4">
        </head><body>
        <video src="https://example.com/clip.mp4"></video>
        </body></html>"""
        info = _extract(page)
        urls = [f.url for f in info.formats]
        self.assertEqual(len(urls), len(set(urls)))

    def test_no_media_raises(self) -> None:
        page = "<html><body><p>Nothing here</p></body></html>"
        with self.assertRaises(ExtractorError):
            _extract(page)


if __name__ == "__main__":
    unittest.main()
