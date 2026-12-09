"""Offline tests split from test_improvements3.py by subject."""

from __future__ import annotations
import unittest
from nexdl.extractors.youtube import YouTubeIE
from tests.fakes import FakeHttpClient
from tests.test_youtube import PLAYER_RESPONSE


class YouTubeKeyTests(unittest.TestCase):
    def test_api_key_override(self) -> None:
        http = FakeHttpClient(post_data=PLAYER_RESPONSE)
        YouTubeIE(http=http).extract(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ", api_key="CUSTOM_KEY"
        )
        self.assertIn("key=CUSTOM_KEY", http.calls[-1][1])
