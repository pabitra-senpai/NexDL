"""Format selection and media downloading (plain HTTP, HLS/DASH via ffmpeg)."""

from __future__ import annotations

import hashlib
import http.client
import os
import re
import time
from typing import Any
from collections.abc import Callable

from ..exceptions import DownloadError, NetworkError
from ..models import Format, MediaInfo
from ..networking import HttpClient
from ..utils import format_template
from .dash import DashMixin
from .hls import HlsMixin
from .postprocess import PostprocessMixin
from .types import DecryptCallback, ProgressCallback


def _matches(fmt: Format, expression: str) -> bool:
    expression = expression.strip()
    if not expression:
        return True
    for part in expression.split("&"):
        part = part.strip()
        if part in {"mp4", "webm", "m4a", "mp3", "m3u8"}:
            if fmt.ext != part:
                return False
            continue
        match = re.match(
            r"(height|width|tbr|fps)\s*(<=|>=|==|!=|=|<|>)\s*(\d+(?:\.\d+)?)", part
        )
        if match:
            key, op, value = match.group(1), match.group(2), float(match.group(3))
            actual = getattr(fmt, key, None)
            if actual is None:
                return False
            actual = float(actual)
            tests = {
                "<=": actual <= value,
                ">=": actual >= value,
                "==": actual == value,
                "=": actual == value,
                "<": actual < value,
                ">": actual > value,
                "!=": actual != value,
            }
            if not tests[op]:
                return False
            continue
        match = re.match(r"(acodec|vcodec|ext|protocol|id|format_id|source)\s*(==|!=|=)\s*([^\s]+)", part)
        if match:
            key, op, expected = match.groups()
            actual = str(getattr(fmt, "format_id" if key in {"id", "format_id"} else key, "") or "")
            if op == "!=" and actual == expected:
                return False
            if op != "!=" and actual != expected:
                return False
            continue
    return True


def select_formats(info: MediaInfo, spec: str = "best") -> list[Format]:
    """Resolve a yt-dlp-like selector, trying ``/`` alternatives in order."""
    last: DownloadError | None = None
    for option in (spec or "best").split("/"):
        try:
            return _select_formats(info, option)
        except DownloadError as exc:
            last = exc
    raise last or DownloadError(f"No formats match selector: {spec}")


def _select_formats(info: MediaInfo, spec: str) -> list[Format]:
    """Resolve one selector alternative into concrete formats."""
    spec = (spec or "best").strip()
    selected: list[Format] = []
    for token in spec.split("+"):
        token = token.strip()
        if not token:
            continue
        head = re.match(r"^([^\[]*)(.*)$", token)
        prefix = (head.group(1) if head else token).strip()
        brackets = re.findall(r"\[([^\]]*)\]", head.group(2) if head else "")
        expression = " & ".join(brackets)
        # Bare "id=140" / "format_id=140" is an expression, not a format id.
        if not brackets and re.match(r"(?:id|format_id)\s*(?:==|=|!=)\s*\S+$", token):
            prefix, expression = "best", token
        pool = [f for f in info.formats if _matches(f, expression)]
        mode = prefix.strip().lower() or "best"
        if mode in {"audio", "bestaudio"}:
            pool = [f for f in pool if f.is_audio_only]
        elif mode in {"video", "bestvideo"}:
            pool = [f for f in pool if f.is_video_only]
        elif mode == "worst":
            pass
        elif mode != "best":
            by_id = next((f for f in info.formats if f.format_id == prefix.strip()), None)
            if by_id is None:
                raise DownloadError(f"Unknown format id: {prefix.strip()}")
            pool = [by_id]
        if not pool:
            raise DownloadError(f"No formats match selector: {token}")
        # "best"/"worst" mean a playable file: prefer muxed formats over
        # single-stream ones; when only separate streams match, pair them so
        # the downloader can merge them instead of returning a silent video.
        if mode in {"best", "worst"}:
            progressive = [f for f in pool if f.is_progressive]
            if progressive:
                pool = progressive
            else:
                videos = [f for f in pool if f.is_video_only]
                audios = [f for f in pool if f.is_audio_only]
                if videos and audios:
                    videos.sort(key=lambda f: f.quality)
                    audios.sort(key=lambda f: f.quality)
                    pick = 0 if mode == "worst" else -1
                    selected.extend([videos[pick], audios[pick]])
                    continue
        pool.sort(key=lambda f: f.quality)
        selected.append(pool[0] if mode == "worst" else pool[-1])

    unique: list[Format] = []
    for fmt in selected:
        if fmt not in unique:
            unique.append(fmt)
    return unique




class Downloader(PostprocessMixin, HlsMixin, DashMixin):
    def __init__(
        self,
        http: HttpClient | None = None,
        ffmpeg: str | None = "ffmpeg",
        chunk_size: int = 64 * 1024,
        max_workers: int = 1,
        cancel_check: Callable[[], bool] | None = None,
        segment_retries: int = 2,
        decrypt_segment: DecryptCallback | None = None,
        limit_rate: int | None = None,
        live_duration: float | None = None,
        live_poll: float = 1.0,
        reuse_connections: bool = True,
    ) -> None:
        self.http = http or HttpClient()
        self.ffmpeg = ffmpeg
        self.chunk_size = chunk_size
        self.max_workers = max(1, max_workers)
        self.cancel_check = cancel_check
        self.segment_retries = max(0, segment_retries)
        self.decrypt_segment = decrypt_segment
        self.hls_key: bytes | None = None
        self.hls_iv: bytes | None = None
        self.limit_rate = limit_rate
        self.live_duration = live_duration
        self.live_poll = max(0.1, live_poll)
        # Only plain HttpClient instances use the pooled connection path;
        # custom/test clients keep their own open() implementation.
        self.reuse_connections = (
            reuse_connections and type(self.http) is HttpClient
            and self.http.proxies is None and self.http.cookiejar is None
        )
        self.last_subtitles: list[str] = []
        self.last_sidecars: list[str] = []

    def _cancelled(self) -> bool:
        if self.cancel_check is None:
            return False
        try:
            return bool(self.cancel_check())
        except Exception as exc:  # user callback: any error must not break a job
            self.http._log(f"cancel_check failed: {exc}")
            return False

    def _throttle(self, n: int) -> None:
        """Sleep if the download is faster than ``limit_rate`` bytes/sec."""
        if not self.limit_rate:
            return
        now = time.monotonic()
        if not hasattr(self, "_rate_start"):
            self._rate_start = now
        if not hasattr(self, "_rate_downloaded"):
            self._rate_downloaded = 0
        self._rate_downloaded += n
        expected = self._rate_downloaded / self.limit_rate
        elapsed = now - self._rate_start
        delay = expected - elapsed
        if delay > 0:
            time.sleep(delay)

    def _with_retry(self, operation: Callable[[], Any], name: str) -> Any:
        """Retry a transient segment request with a small linear backoff."""
        last: Exception | None = None
        for attempt in range(self.segment_retries + 1):
            if self._cancelled():
                raise DownloadError("Download cancelled")
            try:
                return operation()
            except DownloadError:
                raise
            except (NetworkError, OSError, ValueError, http.client.HTTPException) as exc:
                last = exc
                if attempt < self.segment_retries:
                    time.sleep(0.25 * (attempt + 1))
        raise DownloadError(
            f"{name} failed after {self.segment_retries + 1} attempts: {last}"
        ) from last

    def _open_segment(self, url: str, headers: dict[str, str], index: int) -> Any:
        """Open one segment with retry; the stream body stays incremental."""
        opener = self.http.open_reused if self.reuse_connections else self.http.open
        return self._with_retry(
            lambda: opener(url, headers=headers), f"Segment {index}"
        )

    @staticmethod
    def _verify_checksum(path: str, expected: str | None) -> None:
        if not expected:
            return
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        actual = digest.hexdigest()
        if actual != expected.strip().lower():
            raise DownloadError(f"Checksum mismatch for {path}: {actual} != {expected}")

    def download(
        self,
        info: MediaInfo,
        output: str = "%(title)s-%(id)s.%(ext)s",
        format_spec: str = "best",
        overwrite: bool = False,
        progress: ProgressCallback | None = None,
        merge: bool = True,
        subtitles: bool = False,
        sub_langs: list[str] | None = None,
        sub_format: str = "vtt",
        autonumber: int | None = None,
        write_info_json: bool = False,
        write_thumbnail: bool = False,
        write_description: bool = False,
        add_metadata: bool = False,
        embed_thumbnail: bool = False,
        convert_format: str | None = None,
        extract_audio: bool = False,
        audio_format: str = "mp3",
        embed_subs: bool = False,
        split_chapters: bool = False,
    ) -> str:
        formats = select_formats(info, format_spec)
        if len(formats) == 1:
            fmt = formats[0]
            ext = "mp4" if fmt.protocol in {"hls", "dash"} else fmt.ext
            path = format_template(output, info, ext, autonumber=autonumber)
            if fmt.protocol in {"hls", "dash"}:
                path = self._save_manifest(fmt, path, overwrite, progress)
            else:
                path = self._save(fmt, path, overwrite=overwrite, progress=progress)
        elif len(formats) == 2 and merge:
            path = self._merge_download(info, formats, output, overwrite, progress, autonumber)
        else:
            raise DownloadError(
                "Select exactly one format, or two formats with merge enabled"
            )
        if add_metadata or embed_thumbnail or convert_format:
            path = self._postprocess(
                info, path, add_metadata, embed_thumbnail, convert_format
            )
        if extract_audio:
            path = self._extract_audio(path, audio_format)
        if embed_subs:
            path = self._embed_subtitles(info, path)
        if split_chapters:
            path = self._split_chapters(info, path)
        self.last_subtitles = []
        if subtitles and info.subtitles:
            self.last_subtitles = self._save_subtitles(info, path, sub_langs, sub_format)
        self.last_sidecars = []
        if write_info_json or write_thumbnail or write_description:
            self.last_sidecars = self._write_sidecars(
                info, path, write_info_json, write_thumbnail, write_description
            )
        return path

    def _store(self, fmt: Format, path: str, overwrite: bool, progress: ProgressCallback | None) -> str:
        if fmt.protocol in {"hls", "dash"} or fmt.ext in {"m3u8", "mpd"}:
            return self._save_manifest(fmt, path, overwrite, progress)
        return self._save(fmt, path, overwrite, progress)

    def _save(
        self,
        fmt: Format,
        path: str,
        overwrite: bool,
        progress: ProgressCallback | None,
    ) -> str:
        if os.path.exists(path) and not overwrite:
            raise DownloadError(f"Output already exists: {path} (use overwrite=True)")

        if fmt.protocol in {"hls", "dash"} or fmt.ext in {"m3u8", "mpd"}:
            return self._save_manifest(fmt, path, overwrite, progress)

        part = path + ".part"
        start = 0
        if os.path.exists(part) and not overwrite:
            complete = False
            try:
                head = self.http.head(fmt.url, headers=fmt.http_headers)
                expected = int(head.headers.get("content-length") or 0) or None
                if expected and os.path.getsize(part) >= expected:
                    complete = True
            except (NetworkError, OSError, ValueError) as exc:
                self.http._log(f"resume probe failed: {exc}")
            if complete:
                os.replace(part, path)
                return path
            if self.http.supports_range(fmt.url, fmt.http_headers):
                start = os.path.getsize(part)
            else:
                os.remove(part)
        headers = dict(fmt.http_headers)
        try:
            try:
                stream = self.http.open(fmt.url, headers=headers, start=start)
            except NetworkError as exc:
                if start and "416" in str(exc):
                    os.replace(part, path)
                    return path
                raise
            with stream as response:
                if response.status >= 400:
                    raise DownloadError(f"HTTP {response.status} for {fmt.url}")
                if start and response.status != 206:
                    start = 0
                total = int(response.headers.get("content-length") or 0) or None
                if total is not None and start:
                    total += start
                mode = "ab" if start else "wb"
                begun = time.monotonic()
                downloaded = start
                with open(part, mode) as handle:
                    for chunk in response.iter_content(self.chunk_size):
                        if self._cancelled():
                            raise DownloadError("Download cancelled")
                        if not chunk:
                            continue
                        handle.write(chunk)
                        downloaded += len(chunk)
                        self._throttle(len(chunk))
                        if progress:
                            elapsed = max(time.monotonic() - begun, 0.001)
                            progress(downloaded, total, (downloaded - start) / elapsed)
            if os.path.getsize(part) == 0:
                raise DownloadError(f"Downloaded file is empty: {fmt.url}")
            self._verify_checksum(part, fmt.sha256)
            os.replace(part, path)
            return path
        finally:
            if not os.path.exists(path) and os.path.exists(part):
                pass  # keep partial file so the user can resume
