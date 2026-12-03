"""Opt-in live smoke tests.

Run with: ``NEXDL_LIVE_TESTS=1 python3 -m unittest tests.test_live_smoke -v``
These hit real sites and are skipped by default, so the normal suite stays offline.
"""

from __future__ import annotations

import os
import unittest

from nexdl import extract_info


@unittest.skipUnless(os.environ.get("NEXDL_LIVE_TESTS"), "set NEXDL_LIVE_TESTS=1")
class LiveSmokeTests(unittest.TestCase):
    def test_youtube_metadata(self) -> None:
        info = extract_info(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ", timeout=20
        )
        self.assertTrue(info.formats)
        self.assertEqual(info.id, "dQw4w9WgXcQ")


if __name__ == "__main__":
    unittest.main()
