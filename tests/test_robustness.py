"""Offline regression tests for the robustness batch."""

from __future__ import annotations

import hashlib
import os
import tempfile
import unittest
from typing import Any
from re import Match
from unittest.mock import patch

from nexdl.cli import _Archive, build_parser
from nexdl.downloader import Downloader
from nexdl.exceptions import DownloadError, ExtractorError, NetworkError
from nexdl.extractors import EXTRACTOR_LOAD_ERRORS, _load_external_extractors
from nexdl.extractors.common import InfoExtractor
from nexdl.models import Format, MediaInfo
from nexdl.networking import HttpClient
from nexdl.utils import parse_mpd
from tests.test_downloader import _StreamClient


class _BrokenIE(InfoExtractor):
    IE_NAME = "broken"
    _VALID_URL = r"https?://broken\.example/"

    def _extract(self, match: Match[str], url: str, **opts: Any) -> MediaInfo:
        raise ValueError("site changed its markup")


class ExtractorGuardTests(unittest.TestCase):
    def test_unexpected_error_is_wrapped(self) -> None:
        with self.assertRaisesRegex(ExtractorError, "site changed its markup"):
            _BrokenIE().extract("https://broken.example/video")

    def test_extractor_retry_is_opt_in(self) -> None:
        calls: list[int] = []

        class _RetryIE(_BrokenIE):
            def _extract(self, match: Any, url: str, **opts: Any) -> MediaInfo:
                calls.append(1)
                if len(calls) < 3:
                    raise ValueError("temporary")
                return MediaInfo(
                    id="x", title="t", webpage_url=url,
                    formats=[Format("https://x/v.mp4", "0")],
                )

        with patch("nexdl.extractors.common.time.sleep"):
            info = _RetryIE().extract(
                "https://broken.example/video", extractor_retries=2
            )
        self.assertEqual(len(calls), 3)
        self.assertEqual(info.id, "x")


class RedirectAllowlistTests(unittest.TestCase):
    def test_final_url_is_checked(self) -> None:
        class _Resp:
            status = 200
            headers: dict[str, str] = {}

            def geturl(self) -> str:
                return "https://evil.example/page"

            def read(self) -> bytes:
                return b"ok"

            def __enter__(self) -> _Resp:
                return self

            def __exit__(self, *args: Any) -> None:
                pass

        with patch("urllib.request.urlopen", return_value=_Resp()):
            with self.assertRaisesRegex(NetworkError, "not allowed after redirect"):
                HttpClient(allowed_hosts=["good.example"]).get_text(
                    "https://good.example/page"
                )


class ChecksumTests(unittest.TestCase):
    def test_checksum_pass_and_fail(self) -> None:
        payload = b"video-bytes"
        digest = hashlib.sha256(payload).hexdigest()
        info = MediaInfo(
            id="c",
            title="t",
            webpage_url="https://example.com",
            formats=[Format("https://x/v.mp4", "0", ext="mp4", sha256=digest)],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "ok.mp4")
            Downloader(http=_StreamClient(payload), ffmpeg=None).download(info, path)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), payload)

            info.formats[0].sha256 = "0" * 64
            with self.assertRaisesRegex(DownloadError, "Checksum mismatch"):
                Downloader(http=_StreamClient(payload), ffmpeg=None).download(
                    info, os.path.join(tmp, "bad.mp4")
                )


class PluginDiagnosticsTests(unittest.TestCase):
    def test_broken_plugin_is_recorded(self) -> None:
        class _EP:
            name = "broken-plugin"

            def load(self) -> Any:
                raise RuntimeError("import failed")

        before = len(EXTRACTOR_LOAD_ERRORS)
        self.assertEqual(_load_external_extractors([_EP()]), [])
        self.assertEqual(len(EXTRACTOR_LOAD_ERRORS), before + 1)
        self.assertIn("broken-plugin", EXTRACTOR_LOAD_ERRORS[-1])


class DashTimeTests(unittest.TestCase):
    def test_time_template_segment_urls(self) -> None:
        mpd = """<MPD mediaPresentationDuration="PT4S"><Period><AdaptationSet
          mimeType="video/mp4"><SegmentTemplate timescale="1" duration="2"
          media="seg-$Number$-$Time$.m4s" initialization="init.mp4"/>
          <Representation id="v" bandwidth="1000000"/></AdaptationSet></Period></MPD>"""
        entries = parse_mpd(mpd, "https://example.com/dash/")
        self.assertEqual(len(entries), 1)
        urls = entries[0]["segment_urls"]
        self.assertEqual(len(urls), 2)
        self.assertIn("seg-1-0.m4s", urls[0])
        self.assertIn("seg-2-2.m4s", urls[1])


class ArchiveLockTests(unittest.TestCase):
    def test_add_creates_lock_and_loads(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "done.txt")
            archive = _Archive(path)
            archive.load()
            archive.add("abc")
            self.assertTrue(os.path.exists(path + ".lock"))
            restored = _Archive(path)
            restored.load()
            self.assertTrue(restored.has("abc"))

    def test_diagnostics_flag(self) -> None:
        args = build_parser().parse_args(["--diagnostics", "https://x"])
        self.assertTrue(args.diagnostics)


if __name__ == "__main__":
    unittest.main()
