"""Offline tests split from test_batch2.py by subject."""

from __future__ import annotations
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch
from nexdl.exceptions import NexDLError
from nexdl.rules_update import update_rules
from tests.fakes import FakeHttpClient


class RulesUpdateTests(unittest.TestCase):
    def test_update_rules_writes_valid_files(self) -> None:
        index = {"rules": ["site.json", "../evil.json", "_template.json"]}
        rule = {"name": "site", "url_pattern": "(?ix)^https?://site\\.invalid/", "formats": []}

        def handler(url: str) -> Any:
            if url.endswith("index.json"):
                return index
            if url.endswith("site.json"):
                return rule
            return {}

        http = FakeHttpClient(handler=handler)
        with tempfile.TemporaryDirectory() as tmp:
            with patch("nexdl.rules_update.user_rules_dir", return_value=Path(tmp)):
                written = update_rules("https://example.com/rules/", http=http)
        self.assertEqual(len(written), 1)
        self.assertTrue(Path(written[0]).name == "site.json")

    def test_https_required(self) -> None:
        with self.assertRaisesRegex(NexDLError, "HTTPS"):
            update_rules("http://example.com/rules/")
