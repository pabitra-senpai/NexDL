"""Offline tests for response-size and decompression limits."""

from __future__ import annotations

import gzip
import unittest
import urllib.error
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


class RetryPolicyTests(unittest.TestCase):
    def test_exponential_backoff_with_jitter_cap(self) -> None:
        client = HttpClient()
        with patch("nexdl.networking.random.uniform", return_value=0.0):
            self.assertEqual(client._retry_delay(None, 0), 0.5)
            self.assertEqual(client._retry_delay(None, 1), 1.0)
            self.assertEqual(client._retry_delay(None, 2), 2.0)
            self.assertEqual(client._retry_delay(None, 20), 30.0)
        with patch("nexdl.networking.random.uniform", side_effect=lambda lo, hi: hi):
            self.assertLessEqual(client._retry_delay(None, 20), 30.0)

    def test_retry_after_honoured_and_capped(self) -> None:
        client = HttpClient()
        error = urllib.error.HTTPError(
            "https://example.com", 429, "slow down", {"Retry-After": "7"}, None
        )
        self.assertEqual(client._retry_delay(error, 0), 7.0)
        error.headers = {"Retry-After": "120"}
        self.assertEqual(client._retry_delay(error, 0), 30.0)

    def test_cli_retries_flag(self) -> None:
        from nexdl.cli import build_parser

        self.assertEqual(build_parser().parse_args(["--retries", "5"]).retries, 5)


if __name__ == "__main__":
    unittest.main()
