"""Offline tests split from test_batch2.py by subject."""

from __future__ import annotations
import unittest
from nexdl.playlist import extract_playlist
from tests.fakes import FakeHttpClient


class MixTests(unittest.TestCase):
    def test_mix_no_results_message(self) -> None:
        http = FakeHttpClient(post_data={})
        with self.assertRaisesRegex(Exception, "Mix|single video"):
            extract_playlist(
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=RDabc123",
                http=http,
            )
