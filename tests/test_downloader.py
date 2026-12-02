import os
import tempfile
import unittest
from typing import Any, Iterator

from nexdl.downloader import Downloader, select_formats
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

    def open(self, url: str, headers: dict[str, str] | None = None, method: str = "GET") -> StreamResponse:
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
        self.assertEqual(select_formats(self.info, "best")[0].format_id, "137")
        self.assertEqual(select_formats(self.info, "worst")[0].format_id, "140")

    def test_filter(self) -> None:
        self.assertEqual(select_formats(self.info, "best[height<=720]")[0].format_id, "22")
        self.assertEqual(select_formats(self.info, "audio")[0].format_id, "140")
        self.assertEqual([f.format_id for f in select_formats(self.info, "22+140")], ["22", "140"])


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

    def open(self, url: str, headers: dict[str, str] | None = None, method: str = "GET") -> StreamResponse:
        return _FakeStream(b"DATA")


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


if __name__ == "__main__":
    unittest.main()
