"""Offline tests split from test_improvements2.py by subject."""

from __future__ import annotations
import os
import tempfile
import unittest
from typing import Any
from nexdl.downloader import Downloader
from nexdl.exceptions import DownloadError
from nexdl.models import Format, MediaInfo
from nexdl.networking import StreamResponse
from tests.fakes import FakeHttpClient
from tests.test_networking import _PayloadStream

class _SubClient(FakeHttpClient):
    def __init__(self, texts: dict[str, str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.texts = texts

    def get_text(self, url: str, **kwargs: Any) -> str:
        self.calls.append(("GET", url, kwargs))
        return self.texts.get(url, self.text)

    def open(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        method: str = "GET",
        start: int = 0,
        timeout: float | None = None,
    ) -> StreamResponse:
        return _PayloadStream(b"video")

class EncryptedHlsTests(unittest.TestCase):
    PLAYLIST = (
        "#EXTM3U\n"
        '#EXT-X-KEY:METHOD=AES-128,URI="key.bin"\n'
        "#EXTINF:4,\nseg1.ts\n"
    )

    class _Client(FakeHttpClient):
        def get_text(self, url: str, **kwargs: Any) -> str:
            return EncryptedHlsTests.PLAYLIST

        def open(
            self,
            url: str,
            headers: dict[str, str] | None = None,
            method: str = "GET",
            start: int = 0,
            timeout: float | None = None,
        ) -> StreamResponse:
            return _PayloadStream(b"abc")

    def test_decrypt_callback_and_rejection(self) -> None:
        info = MediaInfo(
            id="e1",
            title="Enc",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/p.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        seen: list[dict[str, str]] = []

        def decrypt(data: bytes, attrs: dict[str, str]) -> bytes:
            seen.append(attrs)
            return bytes(byte ^ 1 for byte in data)

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "enc.mp4")
            Downloader(http=self._Client(), ffmpeg=None, decrypt_segment=decrypt).download(
                info, path
            )
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"`cb")
            self.assertEqual(seen[0]["URI"], "https://example.com/key.bin")

            with self.assertRaisesRegex(
                DownloadError, "decrypt_segment|AES-128|decryption"
            ):
                Downloader(http=self._Client(), ffmpeg=None).download(
                    info, os.path.join(tmp, "reject.mp4")
                )
