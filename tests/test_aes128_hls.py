"""Offline test: default AES-128 HLS decryption (no bundled keys)."""

from __future__ import annotations

import os
import tempfile
import unittest
from typing import Any

from nexdl.cookies import _AES
from nexdl.downloader import Downloader
from nexdl.models import Format, MediaInfo
from nexdl.networking import Response, StreamResponse


class _KeyClient:
    """Minimal client: playlist + key + one encrypted segment."""

    def __init__(self, key: bytes, iv: bytes, ciphertext: bytes) -> None:
        self.key = key
        self.iv = iv
        self.ciphertext = ciphertext
        self.playlist = self.make_playlist(iv)

    @staticmethod
    def make_playlist(iv: bytes | None = None) -> str:
        key_line = "#EXT-X-KEY:METHOD=AES-128,URI=\"https://example.com/key.bin\""
        if iv is not None:
            key_line += f",IV=0x{iv.hex()}"
        return (
            "#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:0\n"
            f"{key_line}\n#EXTINF:4,\nseg1.ts\n#EXT-X-ENDLIST\n"
        )

    def get_text(self, url: str, **kwargs: Any) -> str:
        return self.playlist

    def get(self, url: str, **kwargs: Any) -> Response:
        return Response(url=url, status=200, headers={}, content=self.key)

    def head(self, url: str, **kwargs: Any) -> Response:
        return Response(url=url, status=200, headers={}, content=b"")

    def open(self, url: str, **kwargs: Any) -> StreamResponse:
        class _Stream(StreamResponse):
            def __init__(self, payload: bytes) -> None:
                self.payload = payload
                self.status = 200
                self.headers = {"content-length": str(len(payload))}
                self.url = url
                self._response = type("_Noop", (), {"close": lambda self: None})()

            def iter_content(self, chunk_size: int = 64 * 1024) -> Any:
                yield self.payload

        return _Stream(self.ciphertext)


class Aes128HlsTests(unittest.TestCase):
    def test_default_decrypt(self) -> None:
        key = bytes(range(16))
        iv = bytes(range(16, 32))
        plaintext = b"This is the decrypted segment payload!"
        pad = 16 - (len(plaintext) % 16)
        padded = plaintext + bytes([pad]) * pad
        aes = _AES(key)
        previous = iv
        blocks = []
        for offset in range(0, len(padded), 16):
            enc = aes.encrypt_block(
                bytes(a ^ b for a, b in zip(padded[offset : offset + 16], previous, strict=False))
            )
            blocks.append(enc)
            previous = enc
        ciphertext = b"".join(blocks)

        info = MediaInfo(
            id="aes", title="AES", webpage_url="https://example.com/p",
            formats=[Format("https://example.com/p.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "aes.mp4")
            client = _KeyClient(key, iv, ciphertext)
            client.playlist = _KeyClient.make_playlist(iv)
            Downloader(http=client, ffmpeg=None).download(info, path)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), plaintext)

    def test_sample_aes_rejected(self) -> None:
        info = MediaInfo(
            id="drm", title="DRM", webpage_url="https://example.com/p",
            formats=[Format("https://example.com/p.m3u8", "0", ext="m3u8", protocol="hls")],
        )

        client = _KeyClient(b"", b"", b"")
        client.playlist = (
            "#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI=\"skd://x\"\n"
            "#EXTINF:4,\nseg1.ts\n#EXT-X-ENDLIST\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(Exception, "SAMPLE-AES"):
                Downloader(http=client, ffmpeg=None).download(
                    info, os.path.join(tmp, "x.mp4")
                )


if __name__ == "__main__":
    unittest.main()
