"""Offline tests for batch 2: variants, bot-protection, Mix, rules, browser."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from typing import Any
from unittest.mock import patch

from nexdl.downloader import Downloader
from nexdl.exceptions import NetworkError, NexDLError
from nexdl.models import Format, MediaInfo
from nexdl.networking import HttpClient
from nexdl.playlist import extract_playlist
from nexdl.rules_update import update_rules
from tests.fakes import FakeHttpClient


class VariantSelectionTests(unittest.TestCase):
    def test_variant_selected_by_format_id(self) -> None:
        master = (
            "#EXTM3U\n"
            '#EXT-X-STREAM-INF:BANDWIDTH=500000,RESOLUTION=640x360,NAME="360p"\n'
            "low.m3u8\n"
            '#EXT-X-STREAM-INF:BANDWIDTH=2000000,RESOLUTION=1280x720,NAME="720p"\n'
            "high.m3u8\n"
        )
        media = "#EXTM3U\n#EXTINF:4,\nseg.ts\n#EXT-X-ENDLIST\n"

        class Client(FakeHttpClient):
            def get_text(self, url: str, **kwargs: Any) -> str:
                self.calls.append(("GET", url, kwargs))
                if url.endswith("master.m3u8"):
                    return master
                return media

            def open(self, url: str, headers: Any = None, **kwargs: Any) -> Any:
                class Stream:
                    status = 200
                    headers = {"content-length": "3"}

                    def __enter__(self):
                        return self

                    def __exit__(self, *args):
                        pass

                    def iter_content(self, chunk_size=1024):
                        yield b"OK"

                return Stream()

        info = MediaInfo(
            id="v", title="V", webpage_url="https://example.com/p",
            formats=[
                Format(
                    "https://example.com/master.m3u8", "variant-360p",
                    ext="m3u8", protocol="hls", height=360, tbr=500,
                )
            ],
        )
        with tempfile.TemporaryDirectory() as tmp:
            # Patch get_text on the instance so FakeHttpClient handler is not used.
            client = Client()
            Downloader(http=client, ffmpeg=None).download(info, os.path.join(tmp, "a.mp4"))
        self.assertTrue(any("low.m3u8" in c[1] for c in client.calls if c[0] == "GET"))


class BotProtectionTests(unittest.TestCase):
    def test_cloudflare_error_is_clear(self) -> None:
        error = urllib.error.HTTPError(
            "https://example.com", 403, "Forbidden",
            {"Server": "cloudflare", "cf-mitigated": "challenge"}, None,
        )
        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(NetworkError, "bot protection|Cloudflare"):
                HttpClient(retries=0).get("https://example.com")


class MixTests(unittest.TestCase):
    def test_mix_no_results_message(self) -> None:
        http = FakeHttpClient(post_data={})
        with self.assertRaisesRegex(Exception, "Mix|single video"):
            extract_playlist(
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDabc123",
                http=http,
            )


class RulesUpdateTests(unittest.TestCase):
    def test_update_rules_writes_valid_files(self) -> None:
        index = {"rules": ["site.json", "../evil.json", "_template.json"]}
        rule = {"name": "site", "url_pattern": "(?ix)^https?://site\\.invalid/", "formats": []}

        def handler(url: str) -> Any:
            if url.endswith("index.json"):
                return index
            if url.endswith("site.json"):
                return rule
            return {}

        http = FakeHttpClient(handler=handler)
        with tempfile.TemporaryDirectory() as tmp:
            with patch("nexdl.rules_update.user_rules_dir", return_value=Path(tmp)):
                written = update_rules("https://example.com/rules/", http=http)
        self.assertEqual(len(written), 1)
        self.assertTrue(Path(written[0]).name == "site.json")

    def test_https_required(self) -> None:
        with self.assertRaisesRegex(NexDLError, "HTTPS"):
            update_rules("http://example.com/rules/")


class BrowserDetectTests(unittest.TestCase):
    def test_missing_playwright_clear_error(self) -> None:
        from nexdl.browser import detect_media

        with self.assertRaisesRegex(NexDLError, "Playwright"):
            detect_media("https://example.com")


if __name__ == "__main__":
    unittest.main()
