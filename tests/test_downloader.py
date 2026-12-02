import os
import tempfile
import unittest
from typing import Any, Iterator

from nexdl.downloader import Downloader, select_formats
from nexdl.exceptions import DownloadError, MergeError
from nexdl.models import Format, MediaInfo
from nexdl.networking import HttpClient, StreamResponse
from nexdl.utils import parse_duration, parse_m3u8_master, parse_mpd, sanitize_filename

from tests.fakes import FakeHttpClient


class _FakeStream(StreamResponse):
    def __init__(self, payload: bytes) -> None:
        self.payload = payload
        self.status = 200
        self.headers = {"content-length": str(len(payload))}
        self.url = "https://example.com/v.mp4"
        self._response = type("_Noop", (), {"close": lambda self: None})()

    def iter_content(self, chunk_size: int = 64 * 1024) -> Iterator[bytes]:
        for i in range(0, len(self.payload), chunk_size):
            yield self.payload[i : i + chunk_size]


class _StreamClient(HttpClient):
    def __init__(self, payload: bytes) -> None:
        super().__init__()
        self.payload = payload

    def open(self, url: str, headers: dict[str, str] | None = None, method: str = "GET", start: int = 0) -> StreamResponse:
        return _FakeStream(self.payload)

    def supports_range(self, url: str, headers: dict[str, str] | None = None) -> bool:
        return False


class FormatSelectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.info = MediaInfo(
            id="1",
            title="t",
            webpage_url="https://example.com",
            formats=[
                Format("https://x/360.mp4", "18", width=640, height=360, ext="mp4", tbr=800, vcodec="avc1", acodec="mp4a"),
                Format("https://x/720.mp4", "22", width=1280, height=720, ext="mp4", tbr=2500, vcodec="avc1", acodec="mp4a"),
                Format("https://x/audio.m4a", "140", ext="m4a", tbr=128, vcodec="none", acodec="mp4a"),
                Format("https://x/video.mp4", "137", height=1080, ext="mp4", tbr=4000, vcodec="avc1", acodec="none"),
            ],
        )

    def test_best_and_worst(self) -> None:
        # Muxed formats win: a 720p progressive beats a 1080p video-only.
        self.assertEqual(select_formats(self.info, "best")[0].format_id, "22")
        self.assertEqual(select_formats(self.info, "worst")[0].format_id, "18")

    def test_filter(self) -> None:
        self.assertEqual(select_formats(self.info, "best[height<=720]")[0].format_id, "22")
        self.assertEqual(select_formats(self.info, "audio")[0].format_id, "140")
        self.assertEqual(select_formats(self.info, "video")[0].format_id, "137")
        self.assertEqual([f.format_id for f in select_formats(self.info, "22+140")], ["22", "140"])
        self.assertEqual(select_formats(self.info, "id=140")[0].format_id, "140")
        self.assertEqual(select_formats(self.info, "best[id=140]")[0].format_id, "140")


class UtilsTests(unittest.TestCase):
    def test_duration(self) -> None:
        self.assertEqual(parse_duration("PT1H2M3S"), 3723)
        self.assertEqual(parse_duration("01:02:03"), 3723)
        self.assertEqual(parse_duration("183"), 183)

    def test_filename(self) -> None:
        self.assertEqual(sanitize_filename('a/b:c*d?.mp4'), 'a_b_c_d_.mp4')

    def test_mpd(self) -> None:
        mpd = """<MPD xmlns="urn:mpeg:dash:schema:mpd:2011"><Period><AdaptationSet>
          <Representation id="1" mimeType="video/mp4" width="1920" height="1080" bandwidth="5000000">
            <BaseURL>video.mp4</BaseURL></Representation></AdaptationSet></Period></MPD>"""
        formats = parse_mpd(mpd, "https://example.com/dash/")
        self.assertEqual(len(formats), 1)
        self.assertEqual(formats[0]["height"], 1080)
        self.assertEqual(formats[0]["url"], "https://example.com/dash/video.mp4")

    def test_to_dict_metadata(self) -> None:
        info = MediaInfo(
            id="x",
            title="t",
            webpage_url="https://example.com",
            description="desc",
            timestamp=1700000000,
            subtitles={"en": [{"url": "https://example.com/en.vtt"}]},
        )
        data = info.to_dict()
        self.assertEqual(data["description"], "desc")
        self.assertEqual(data["timestamp"], 1700000000)
        self.assertIn("en", data["subtitles"])

    def test_round_trip(self) -> None:
        info = MediaInfo(
            id="x", title="t", webpage_url="https://example.com",
            description="desc", timestamp=1700000000,
            formats=[Format("https://example.com/v.mp4", "0", ext="mp4", width=640, height=360)],
        )
        restored = MediaInfo.from_dict(info.to_dict())
        self.assertEqual(restored.title, "t")
        self.assertEqual(restored.timestamp, 1700000000)
        self.assertEqual(restored.formats[0].height, 360)

    def test_m3u8_quoted_comma(self) -> None:
        playlist = (
            "#EXTM3U\n"
            '#EXT-X-STREAM-INF:BANDWIDTH=100,RESOLUTION=640x360,NAME="360,hi"\n'
            "360.m3u8\n"
        )
        formats = parse_m3u8_master(playlist, "https://example.com/hls/")
        self.assertEqual(formats[0]["format_id"], "360,hi")

    def test_m3u8(self) -> None:
        playlist = """#EXTM3U
#EXT-X-STREAM-INF:BANDWIDTH=1280000,RESOLUTION=1280x720,NAME=720p
720.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=600000,RESOLUTION=640x360,NAME=360p
360.m3u8
"""
        formats = parse_m3u8_master(playlist, "https://example.com/hls/")
        self.assertEqual(len(formats), 2)
        self.assertEqual(formats[0]["height"], 720)


class _HlsClient(HttpClient):
    def __init__(self) -> None:
        super().__init__()

    def get_text(self, url: str, **kwargs: Any) -> str:
        return "#EXTM3U\n#EXTINF:4,\nseg1.ts\n#EXTINF:4,\nseg2.ts\n"

    def open(self, url: str, headers: dict[str, str] | None = None, method: str = "GET", start: int = 0) -> StreamResponse:
        return _FakeStream(b"DATA")


class _RangeStream(_FakeStream):
    def __init__(self, payload: bytes, status: int) -> None:
        super().__init__(payload)
        self.status = status
        self.headers = {"content-length": str(len(payload))}


class _RangeClient(_StreamClient):
    def __init__(self, payload: bytes) -> None:
        super().__init__(payload)
        self.starts: list[int] = []

    def open(self, url: str, headers: dict[str, str] | None = None, method: str = "GET", start: int = 0) -> StreamResponse:
        self.starts.append(start)
        return _RangeStream(self.payload[start:], 206 if start else 200)

    def supports_range(self, url: str, headers: dict[str, str] | None = None) -> bool:
        return True

    def head(self, url: str, **kwargs: Any) -> Any:
        raise OSError("fake client has no HEAD")


class _PlaylistClient(HttpClient):
    def __init__(self, playlists: dict[str, str]) -> None:
        super().__init__()
        self.playlists = playlists

    def get_text(self, url: str, **kwargs: Any) -> str:
        return self.playlists.get(url, "")

    def open(self, url: str, headers: dict[str, str] | None = None, method: str = "GET", start: int = 0) -> StreamResponse:
        return _FakeStream(("SEG:" + url.rsplit("/", 1)[-1]).encode())


_MASTER_WITH_AUDIO = (
    "#EXTM3U\n"
    '#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="en",DEFAULT=YES,URI="audio.m3u8"\n'
    '#EXT-X-STREAM-INF:BANDWIDTH=1280000,RESOLUTION=1280x720,AUDIO="aud"\n'
    "video.m3u8\n"
)

_DASH_MPD = """<MPD mediaPresentationDuration="PT4S">
  <Period><AdaptationSet mimeType="video/mp4">
    <SegmentTemplate media="seg-$Number$.m4s" initialization="init.mp4"
                     timescale="1" duration="2" startNumber="1"/>
    <Representation id="v" bandwidth="1000000" width="640" height="360"
                    codecs="avc1.4d401f"/>
  </AdaptationSet></Period>
</MPD>"""


class DownloadTests(unittest.TestCase):
    def test_download_hls(self) -> None:
        info = MediaInfo(
            id="hls1",
            title="HLS",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/p.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "hls.mp4")
            result = Downloader(http=_HlsClient(), ffmpeg=None).download(info, path)
            self.assertEqual(result, path)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), b"DATADATA")

    def test_download_http(self) -> None:
        info = MediaInfo(
            id="id1",
            title="Title",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/v.mp4", "0", ext="mp4")],
        )
        payload = b"0123456789" * 100
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "clip.mp4")
            downloaded: list[tuple[int, int | None, float]] = []
            result = Downloader(http=_StreamClient(payload), ffmpeg=None).download(
                info, path, progress=lambda *args: downloaded.append(args)
            )
            self.assertEqual(result, path)
            with open(path, "rb") as handle:
                self.assertEqual(handle.read(), payload)
            self.assertTrue(downloaded)

    def test_concurrent_segments_keep_order(self) -> None:
        info = MediaInfo(
            id="hls4",
            title="HLS parallel",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/p.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        client = _PlaylistClient(
            {"https://example.com/p.m3u8": "#EXTM3U\nseg1.ts\nseg2.ts\nseg3.ts\n"}
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "parallel.mp4")
            Downloader(http=client, ffmpeg=None, max_workers=3).download(info, path)
            with open(path, "rb") as handle:
                data = handle.read()
            self.assertIn(b"seg1.ts", data)
            self.assertLess(data.index(b"seg1.ts"), data.index(b"seg2.ts"))
            self.assertLess(data.index(b"seg2.ts"), data.index(b"seg3.ts"))

    def test_cancel_check(self) -> None:
        info = MediaInfo(
            id="id3",
            title="Cancel",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/v.mp4", "0", ext="mp4")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(DownloadError, "cancelled"):
                Downloader(
                    http=_StreamClient(b"0123456789"),
                    ffmpeg=None,
                    cancel_check=lambda: True,
                ).download(info, os.path.join(tmp, "cancel.mp4"))

    def test_resume_sends_range(self) -> None:
        payload = b"0123456789" * 10
        info = MediaInfo(
            id="id2",
            title="Resume",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/v.mp4", "0", ext="mp4")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "resume.mp4")
            with open(path + ".part", "wb") as handle:
                handle.write(payload[:7])
            client = _RangeClient(payload)
            result = Downloader(http=client, ffmpeg=None).download(info, path)
            with open(result, "rb") as handle:
                self.assertEqual(handle.read(), payload)
            self.assertEqual(client.starts[-1], 7)

    def test_http_client_open_sends_range(self) -> None:
        from unittest.mock import patch

        captured: dict[str, str] = {}

        class _Resp:
            status = 206
            headers: dict[str, str] = {}

            def geturl(self) -> str:
                return "https://example.com/v.mp4"

            def close(self) -> None:
                pass

        def fake_urlopen(req: Any, **kwargs: Any) -> _Resp:
            captured.update({key.lower(): value for key, value in req.header_items()})
            return _Resp()

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            HttpClient().open("https://example.com/v.mp4", start=7)
        self.assertEqual(captured.get("range"), "bytes=7-")

    def test_hls_separate_audio_needs_ffmpeg(self) -> None:
        client = _PlaylistClient(
            {
                "https://example.com/master.m3u8": _MASTER_WITH_AUDIO,
                "https://example.com/video.m3u8": "#EXTM3U\n#EXTINF:4,\nv1.ts\n",
                "https://example.com/audio.m3u8": "#EXTM3U\n#EXTINF:4,\na1.ts\n",
            }
        )
        info = MediaInfo(
            id="hls2",
            title="HLS audio",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/master.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(MergeError, "ffmpeg is required"):
                Downloader(http=client, ffmpeg=None).download(info, os.path.join(tmp, "x.mp4"))

    def test_hls_separate_audio_merged(self) -> None:
        from unittest.mock import patch

        client = _PlaylistClient(
            {
                "https://example.com/master.m3u8": _MASTER_WITH_AUDIO,
                "https://example.com/video.m3u8": "#EXTM3U\n#EXTINF:4,\nv1.ts\n",
                "https://example.com/audio.m3u8": "#EXTM3U\n#EXTINF:4,\na1.ts\n",
            }
        )
        info = MediaInfo(
            id="hls3",
            title="HLS audio",
            webpage_url="https://example.com",
            formats=[Format("https://example.com/master.m3u8", "0", ext="m3u8", protocol="hls")],
        )
        def fake_run(command: list[str], **kwargs: Any) -> Any:
            with open(command[-1], "wb") as handle:  # ffmpeg writes the final file
                handle.write(b"MERGED")
            return type("Result", (), {"returncode": 0, "stderr": ""})()

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.mp4")
            with patch("nexdl.downloader.shutil.which", return_value="/usr/bin/ffmpeg"), patch(
                "nexdl.downloader.subprocess.run", side_effect=fake_run
            ) as run:
                Downloader(http=client, ffmpeg="ffmpeg").download(info, path)
            self.assertTrue(os.path.exists(path))
            command = run.call_args[0][0]
            self.assertEqual(command.count("-i"), 2)

    def test_dash_segment_template_download(self) -> None:
        entries = parse_mpd(_DASH_MPD, "https://example.com/dash/")
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(entries[0]["segment_urls"]), 2)
        self.assertEqual(entries[0]["init_url"], "https://example.com/dash/init.mp4")
        entry = entries[0]
        fmt = Format(
            "https://example.com/dash/manifest.mpd",
            entry["format_id"],
            ext="mpd",
            protocol="dash",
            segment_urls=entry["segment_urls"],
            init_url=entry["init_url"],
        )
        info = MediaInfo(id="d1", title="DASH", webpage_url="https://example.com", formats=[fmt])
        client = _PlaylistClient({"https://example.com/dash/manifest.mpd": _DASH_MPD})
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "dash.mp4")
            Downloader(http=client, ffmpeg=None).download(info, path)
            with open(path, "rb") as handle:
                data = handle.read()
            self.assertIn(b"SEG:init.mp4", data)
            self.assertIn(b"SEG:seg-1.m4s", data)
            self.assertIn(b"SEG:seg-2.m4s", data)


if __name__ == "__main__":
    unittest.main()
