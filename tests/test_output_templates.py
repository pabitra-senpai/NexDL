"""Offline tests split from test_improvements3.py by subject."""

from __future__ import annotations
import unittest
from nexdl.models import MediaInfo
from nexdl.utils import format_template


class TemplateTests(unittest.TestCase):
    def test_extra_fields(self) -> None:
        info = MediaInfo(
            id="abc",
            title="Title",
            webpage_url="https://example.com",
            duration=3661,
            timestamp=1700000000,
            uploader="Channel",
        )
        info.playlist_id = "PL1"
        result = format_template(
            "%(id)s-%(upload_date)s-%(duration)s-%(channel)s-"
            "%(playlist_id)s-%(autonumber)s.%(ext)s",
            info,
            "mp4",
            autonumber=3,
        )
        self.assertIn("20231114", result)
        self.assertIn("3661", result)
        self.assertIn("Channel", result)
        self.assertIn("PL1", result)
        self.assertTrue(result.endswith("3.mp4"))
