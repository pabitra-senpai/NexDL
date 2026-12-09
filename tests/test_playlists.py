"""Offline tests split from test_improvements2.py, test_improvements3.py by subject."""

from __future__ import annotations
import unittest
from typing import Any
from unittest.mock import patch
from nexdl import extract_playlist, is_playlist_url
from nexdl.cli import build_parser, main
from nexdl.networking import StreamResponse
from tests.fakes import FakeHttpClient
from tests.test_networking import _PayloadStream
import json
from nexdl.cli import main
from nexdl.playlist import PlaylistInfo

class _SubClient(FakeHttpClient):
    def __init__(self, texts: dict[str, str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.texts = texts

    def get_text(self, url: str, **kwargs: Any) -> str:
        self.calls.append(("GET", url, kwargs))
        return self.texts.get(url, self.text)

    def open(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        method: str = "GET",
        start: int = 0,
        timeout: float | None = None,
    ) -> StreamResponse:
        return _PayloadStream(b"video")

class PlaylistTests(unittest.TestCase):
    RESPONSE = {
        "contents": {
            "twoColumnBrowseResultsRenderer": {
                "tabs": [
                    {
                        "tabRenderer": {
                            "content": {
                                "sectionListRenderer": {
                                    "contents": [
                                        {
                                            "itemSectionRenderer": {
                                                "contents": [
                                                    {
                                                        "playlistVideoRenderer": {
                                                            "videoId": "aaaaaaaaaaa",
                                                            "title": {"runs": [{"text": "One"}]},
                                                        }
                                                    },
                                                    {
                                                        "playlistVideoRenderer": {
                                                            "videoId": "bbbbbbbbbbb",
                                                            "title": {"simpleText": "Two"},
                                                        }
                                                    },
                                                ]
                                            }
                                        }
                                    ]
                                }
                            }
                        }
                    }
                ]
            }
        }
    }

    def test_routing_and_flat_entries(self) -> None:
        self.assertTrue(is_playlist_url("https://www.youtube.com/playlist?list=PL123"))
        self.assertTrue(is_playlist_url("https://www.youtube.com/@somechannel"))
        self.assertFalse(is_playlist_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"))

        http = FakeHttpClient(post_data=self.RESPONSE)
        info = extract_playlist(
            "https://www.youtube.com/playlist?list=PL123", http=http, playlist_end=1
        )
        self.assertEqual(info.id, "PL123")
        self.assertEqual(len(info.entries), 1)
        self.assertEqual(info.entries[0]["title"], "One")
        self.assertIn("playlist?key=", http.calls[-1][1])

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
