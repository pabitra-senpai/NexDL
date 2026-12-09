"""Offline tests split from test_batch2.py by subject."""

from __future__ import annotations
import unittest
import urllib.error
from unittest.mock import patch
from nexdl.exceptions import NetworkError
from nexdl.networking import HttpClient


class BotProtectionTests(unittest.TestCase):
    def test_cloudflare_error_is_clear(self) -> None:
        error = urllib.error.HTTPError(
            "https://example.com", 403, "Forbidden",
            {"Server": "cloudflare", "cf-mitigated": "challenge"}, None,
        )
        with patch("urllib.request.urlopen", side_effect=error):
            with self.assertRaisesRegex(NetworkError, "bot protection|Cloudflare"):
                HttpClient(retries=0).get("https://example.com")
