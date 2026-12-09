"""Offline tests split from test_improvements2.py by subject."""

from __future__ import annotations
import unittest
from typing import Any
from nexdl.extractors.youtube import YouTubeIE
from nexdl.networking import StreamResponse
from tests.fakes import FakeHttpClient
from tests.test_networking import _PayloadStream
from tests.test_youtube import PLAYER_RESPONSE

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

class YoutubeFallbackTests(unittest.TestCase):
    class _Client(FakeHttpClient):
        def __init__(self) -> None:
            super().__init__()
            self.calls_count = 0

        def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
            self.calls_count += 1
            if self.calls_count == 1:
                return {"playabilityStatus": {"status": "ERROR", "reason": "temporary"}}
            return PLAYER_RESPONSE

    def test_recoverable_error_tries_next_client(self) -> None:
        http = self._Client()
        info = YouTubeIE(http=http).extract("https://youtu.be/dQw4w9WgXcQ")
        self.assertEqual(http.calls_count, 2)
        self.assertEqual(info.id, "dQw4w9WgXcQ")
