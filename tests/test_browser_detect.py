"""Offline tests split from test_batch2.py by subject."""

from __future__ import annotations
import unittest
from nexdl.exceptions import NexDLError


class BrowserDetectTests(unittest.TestCase):
    def test_missing_playwright_clear_error(self) -> None:
        from nexdl.browser import detect_media

        with self.assertRaisesRegex(NexDLError, "Playwright"):
            detect_media("https://example.com")
