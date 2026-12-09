"""Offline tests for live HLS/DASH recording."""

from __future__ import annotations

import os
import tempfile
import unittest
from typing import Any

from nexdl.downloader import Downloader
from nexdl.models import Format, MediaInfo
from nexdl.utils import hls_target_duration, is_dash_live, is_hls_live
from tests.fakes import FakeHttpClient


class _LiveHlsClient(FakeHttpClient):
    """Media playlist grows by one segment on each poll."""

    def __init__(self) -> None:
        super().__init__(text="")
        self.polls = 0

    def get_text(self, url: str, **kwargs: Any) -> str:
        self.polls += 1
        count = min(self.polls, 3)
        return "#EXTM3U\n#EXT-X-TARGETDURATION:4\n" + "".join(
            f"#EXTINF:4,\nseg{i}.ts\n" for i in range(count)
        )

    def open(self, url: str, headers: dict[str, str] | None = None, **kwargs: Any) -> Any:
        class _Stream:
            status = 200
            headers = {"content-length": "4"}

            def __enter__(self) -> "_Stream":
                return self

            def __exit__(self, *args: Any) -> None:
                pass

            def iter_content(self, chunk_size: int = 64 * 1024) -> Any:
                yield url.rsplit("/", 1)[-1].encode()

        return _Stream()


class LiveDetectionTests(unittest.TestCase):
    def test_hls_live(self) -> None:
        self.assertTrue(is_hls_live("#EXTM3U\n#EXTINF:4,\na.ts\n"))
        self.assertFalse(is_hls_live("#EXTM3U\n#EXTINF:4,\na.ts\n#EXT-X-ENDLIST\n"))
        self.assertEqual(hls_target_duration("#EXT-X-TARGETDURATION:6\n"), 6.0)

    def test_dash_live(self) -> None:
        self.assertTrue(is_dash_live('<MPD type="dynamic"></MPD>'))
        self.assertFalse(is_dash_live('<MPD type="static"></MPD>'))


class LiveRecordingTests(unittest.TestCase):
    def test_live_hls_records_new_segments(self) -> None:
        info = MediaInfo(
            id="live", title="Live", webpage_url="https://example.com/live",
            formats=[Format("https://example.com/live/stream.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        client = _LiveHlsClient()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "live.mp4")
            Downloader(
                http=client, ffmpeg=None, live_duration=12, live_poll=0.01
            ).download(info, path)
            with open(path, "rb") as handle:
                data = handle.read()
        # Three distinct segments were published across three polls.
        self.assertIn(b"seg0.ts", data)
        self.assertIn(b"seg1.ts", data)
        self.assertIn(b"seg2.ts", data)
        self.assertGreaterEqual(client.polls, 2)

    def test_cancellation_stops_live_recording(self) -> None:
        info = MediaInfo(
            id="live", title="Live", webpage_url="https://example.com/live",
            formats=[Format("https://example.com/live/stream.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.mp4")
            Downloader(
                http=_LiveHlsClient(), ffmpeg=None,
                live_duration=100, live_poll=0.01,
                cancel_check=lambda: True,
            ).download(info, path)
            # Cancellation before the first poll records no segments.
            self.assertEqual(os.path.getsize(path), 0)

    def test_cli_flags_parse(self) -> None:
        from nexdl.cli import build_parser

        args = build_parser().parse_args(
            ["--live-duration", "30", "--live-poll", "0.5", "https://x"]
        )
        self.assertEqual(args.live_duration, 30)
        self.assertEqual(args.live_poll, 0.5)


if __name__ == "__main__":
    unittest.main()
