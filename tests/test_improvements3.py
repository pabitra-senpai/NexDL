"""Offline regression tests for the 0.2.0 follow-up batch."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from typing import Any
from unittest.mock import patch

from nexdl import extract_info
from nexdl.cli import main
from nexdl.downloader import Downloader
from nexdl.exceptions import UnsupportedURL
from nexdl.extractors.generic import GenericIE
from nexdl.extractors.vimeo import VimeoIE
from nexdl.extractors.youtube import YouTubeIE
from nexdl.models import Format, MediaInfo
from nexdl.playlist import PlaylistInfo
from nexdl.utils import format_template
from tests.fakes import FakeHttpClient
from tests.test_improvements2 import _SubClient
from tests.test_youtube import PLAYER_RESPONSE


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


class SubtitleLanguageTests(unittest.TestCase):
    def test_prefix_match(self) -> None:
        info = MediaInfo(
            id="s",
            title="t",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/v.mp4", "0", ext="mp4")],
            subtitles={
                "en-US": [{"url": "https://example.com/en.vtt", "ext": "vtt"}],
                "fr": [{"url": "https://example.com/fr.vtt", "ext": "vtt"}],
            },
        )
        client = _SubClient({"https://example.com/en.vtt": "EN"})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.mp4")
            dl = Downloader(http=client, ffmpeg=None)
            dl.download(info, path, subtitles=True, sub_langs=["en"])
            self.assertTrue(os.path.exists(path.rpartition(".")[0] + ".en-US.vtt"))
            self.assertEqual(len(dl.last_subtitles), 1)


class YouTubeKeyTests(unittest.TestCase):
    def test_api_key_override(self) -> None:
        http = FakeHttpClient(post_data=PLAYER_RESPONSE)
        YouTubeIE(http=http).extract(
            "https://www.youtube.com/watch?v=dQw4w9WgXcQ", api_key="CUSTOM_KEY"
        )
        self.assertIn("key=CUSTOM_KEY", http.calls[-1][1])


class MoreSubtitleSourcesTests(unittest.TestCase):
    def test_vimeo_text_tracks(self) -> None:
        data = {
            "request": {
                "files": {
                    "progressive": [{"url": "https://cdn.vimeo.com/v.mp4", "quality": "hd"}],
                    "textTracks": [
                        {
                            "url": "https://cdn.vimeo.com/en.vtt",
                            "language": "en",
                            "label": "English",
                        }
                    ],
                }
            },
            "video": {"title": "V"},
        }
        info = VimeoIE(http=FakeHttpClient(json_data=data)).extract(
            "https://vimeo.com/12345"
        )
        self.assertEqual(info.subtitles["en"][0]["name"], "English")

    def test_generic_track_tag(self) -> None:
        page = """<html><body>
          <video src="/media/v.mp4"></video>
          <track src="/subs/en.vtt" srclang="en" label="English">
        </body></html>"""
        info = GenericIE(http=FakeHttpClient(text=page)).extract(
            "https://example.com/page"
        )
        self.assertEqual(info.subtitles["en"][0]["url"], "https://example.com/subs/en.vtt")


class HostAllowlistTests(unittest.TestCase):
    def test_rejects_unlisted_host(self) -> None:
        with self.assertRaises(UnsupportedURL):
            extract_info("https://example.com/x", allowed_hosts=["youtube.com"])


class MergeFilterTests(unittest.TestCase):
    def test_aac_filter_added_when_merging(self) -> None:
        info = MediaInfo(
            id="m",
            title="t",
            webpage_url="https://example.com",
            formats=[
                Format("https://x/v.mp4", "v", ext="mp4", vcodec="avc1", acodec="none"),
                Format("https://x/a.m4a", "a", ext="m4a", vcodec="none", acodec="mp4a"),
            ],
        )
        downloader = Downloader(http=FakeHttpClient(), ffmpeg="ffmpeg")

        def fake_store(fmt: Any, path: str, overwrite: bool, progress: Any) -> str:
            with open(path, "wb") as handle:
                handle.write(b"x")
            return path

        def fake_run(command: list[str], **kwargs: Any) -> Any:
            with open(command[-1], "wb") as handle:
                handle.write(b"merged")
            return type("Result", (), {"returncode": 0, "stderr": ""})()

        with tempfile.TemporaryDirectory() as tmp:
            with patch("nexdl.downloader.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "nexdl.downloader.subprocess.run", side_effect=fake_run
            ) as run, patch.object(downloader, "_store", side_effect=fake_store):
                downloader.download(info, os.path.join(tmp, "out.mp4"))
            command = run.call_args[0][0]
            self.assertIn("aac_adtstoasc", command)


class PlaylistCliTests(unittest.TestCase):
    def test_new_flags_parse(self) -> None:
        from nexdl.cli import build_parser

        args = build_parser().parse_args(
            [
                "--api-key", "K", "--user-agent", "UA", "--referer", "R",
                "--allow-hosts", "youtube.com", "--playlist-start", "3",
                "--playlist-reverse", "https://x",
            ]
        )
        self.assertEqual(args.api_key, "K")
        self.assertEqual(args.playlist_start, 3)
        self.assertTrue(args.playlist_reverse)

    def test_flat_json_start_reverse(self) -> None:
        entries = [
            {"id": f"id{i}", "title": f"T{i}", "url": f"https://youtube.com/watch?v=id{i}"}
            for i in range(3)
        ]
        playlist = PlaylistInfo(id="PL1", webpage_url="https://x", entries=entries)
        printed: list[str] = []

        with patch("nexdl.cli.extract_playlist", return_value=playlist), patch(
            "builtins.print", side_effect=lambda *args: printed.append(str(args[0]))
        ):
            code = main(
                [
                    "--flat-playlist", "--dump-json", "--playlist-start", "2",
                    "--playlist-reverse", "https://www.youtube.com/playlist?list=PL1",
                ]
            )
        self.assertEqual(code, 0)
        payload = json.loads(printed[0])
        self.assertEqual([e["id"] for e in payload["entries"]], ["id2", "id1"])


if __name__ == "__main__":
    unittest.main()
