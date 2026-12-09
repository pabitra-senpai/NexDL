"""Offline tests split from test_batch2.py by subject."""

from __future__ import annotations
import os
import tempfile
import unittest
from typing import Any
from nexdl.downloader import Downloader
from nexdl.models import Format, MediaInfo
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
