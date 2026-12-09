"""Offline tests split from test_batch2.py by subject."""

from __future__ import annotations

import sys
import unittest
from unittest.mock import patch

from nexdl.exceptions import NexDLError


class BrowserDetectTests(unittest.TestCase):
    def test_missing_playwright_clear_error(self) -> None:
        from nexdl.browser import detect_media

        # Simulate a missing Playwright even on machines where it is installed.
        with patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
            with self.assertRaisesRegex(NexDLError, "Playwright"):
                detect_media("https://example.com")


if __name__ == "__main__":
    unittest.main()
