"""Offline tests split from test_improvements2.py by subject."""

from __future__ import annotations
import unittest
from typing import Any
from nexdl.extractors.twitter import TwitterIE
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

class TwitterGuestTests(unittest.TestCase):
    class _Client(FakeHttpClient):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            self.seen: list[str] = []

        def get_json(self, url: str, **kwargs: Any) -> Any:
            self.seen.append(url)
            return {
                "video": {
                    "variants": [
                        {
                            "src": "https://example.com/clip.mp4",
                            "type": "video/mp4",
                            "bitrate": 1000,
                        }
                    ]
                }
            }

        def post_json(self, url: str, payload: Any, **kwargs: Any) -> Any:
            self.seen.append(url)
            return {"guest_token": "guest-123"}

    def test_guest_token_uses_caller_bearer(self) -> None:
        http = self._Client()
        info = TwitterIE(http=http).extract(
            "https://x.com/user/status/1234567890", twitter_bearer="caller-token"
        )
        self.assertEqual(len(info.formats), 1)
        self.assertTrue(any("activate" in url for url in http.seen))
        self.assertTrue(any("token=guest-123" in url for url in http.seen))
