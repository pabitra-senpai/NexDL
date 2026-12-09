"""Offline tests split from test_improvements3.py by subject."""

from __future__ import annotations
import unittest
from nexdl import extract_info
from nexdl.exceptions import UnsupportedURL


class HostAllowlistTests(unittest.TestCase):
    def test_rejects_unlisted_host(self) -> None:
        with self.assertRaises(UnsupportedURL):
            extract_info("https://example.com/x", allowed_hosts=["youtube.com"])
