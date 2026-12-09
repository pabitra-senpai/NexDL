"""Offline tests for response-size and decompression limits."""

from __future__ import annotations

import gzip
import unittest
import zlib
from typing import Any
from unittest.mock import patch

from nexdl.exceptions import NetworkError
from nexdl.networking import HttpClient


class _Response:
    status = 200
    headers: dict[str, str] = {}

    def __init__(self, chunks: list[bytes], encoding: str = "") -> None:
        self.chunks = iter(chunks)
        self.headers = {"Content-Encoding": encoding} if encoding else {}

    def geturl(self) -> str:
        return "https://example.com/x"

    def read(self, size: int = -1) -> bytes:
        chunk = next(self.chunks, b"")
        return chunk[:size] if size > 0 else chunk

    def __enter__(self) -> "_Response":
        return self

    def __exit__(self, *args: Any) -> None:
        pass


class ResponseLimitTests(unittest.TestCase):
    def test_raw_body_over_limit(self) -> None:
        with patch("urllib.request.urlopen", return_value=_Response([b"12345678901"])):
            with self.assertRaisesRegex(NetworkError, "Response exceeds 10 bytes"):
                HttpClient(max_bytes=10).get_text("https://example.com/x")

    def test_decompression_bomb_over_limit(self) -> None:
        payload = gzip.compress(b"x" * 5000)
        with patch("urllib.request.urlopen", return_value=_Response([payload], "gzip")):
            with self.assertRaisesRegex(NetworkError, "Decompressed response exceeds"):
                HttpClient(max_bytes=100).get_text("https://example.com/x")

    def test_small_gzip_body_still_decoded(self) -> None:
        payload = gzip.compress(b"hello gzip")
        with patch("urllib.request.urlopen", return_value=_Response([payload], "gzip")):
            self.assertEqual(
                HttpClient(max_bytes=100).get_text("https://example.com/x"), "hello gzip"
            )

    def test_streaming_is_not_capped(self) -> None:
        response = _Response([b"abcdefgh", b"ijklmnop", b"qrstuvwx"])
        with patch.object(HttpClient, "_urlopen", return_value=response):
            data = b"".join(HttpClient(max_bytes=1).stream("https://example.com/x"))
        self.assertEqual(data, b"abcdefghijklmnopqrstuvwx")


if __name__ == "__main__":
    unittest.main()
