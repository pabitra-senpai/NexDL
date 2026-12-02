"""Format selection and media downloading (plain HTTP, HLS/DASH via ffmpeg)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import urllib.parse
from typing import Any, Callable

from .exceptions import DownloadError, ExtractorError, MergeError
from .models import Format, MediaInfo
from .networking import HttpClient
from .utils import format_template, parse_m3u8_master

ProgressCallback = Callable[[int, int | None, float], None]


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
        match = re.match(r"(height|width|tbr|fps)\s*(<=|>=|==|=|<|>)\s*(\d+(?:\.\d+)?)", part)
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
            }
            if not tests[op]:
                return False
            continue
        match = re.match(r"(acodec|vcodec|ext|protocol|id|format_id)\s*(==|!=|=)\s*([^\s]+)", part)
        if match:
            key, op, value = match.groups()
            actual = str(getattr(fmt, "format_id" if key in {"id", "format_id"} else key, "") or "")
            if op == "!=" and actual == value:
                return False
            if op != "!=" and actual != value:
                return False
            continue
    return True


def select_formats(info: MediaInfo, spec: str = "best") -> list[Format]:
    """Resolve a yt-dlp-like format selector into concrete formats.

    Examples: ``best``, ``worst``, ``best[height<=720]``, ``audio``,
    ``bestvideo+bestaudio``, ``22``, ``18+140``.
    """
    spec = (spec or "best").strip()
    selected: list[Format] = []
    for token in spec.split("+"):
        token = token.strip()
        if not token:
            continue
        prefix, _, bracket = token.partition("[")
        expression = bracket.rstrip("]") if bracket else ""
        # Bare "id=140" / "format_id=140" is an expression, not a format id.
        if not bracket and re.match(r"(?:id|format_id)\s*(?:==|=|!=)\s*\S+$", token):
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
        # single-stream ones; use bestvideo+bestaudio for explicit merging.
        if mode in {"best", "worst"}:
            progressive = [f for f in pool if f.is_progressive]
            if progressive:
                pool = progressive
        pool.sort(key=lambda f: f.quality)
        selected.append(pool[0] if mode == "worst" else pool[-1])

    unique: list[Format] = []
    for fmt in selected:
        if fmt not in unique:
            unique.append(fmt)
    return unique


class Downloader:
    def __init__(
        self,
        http: HttpClient | None = None,
        ffmpeg: str | None = "ffmpeg",
        chunk_size: int = 64 * 1024,
    ) -> None:
        self.http = http or HttpClient()
        self.ffmpeg = ffmpeg
        self.chunk_size = chunk_size

    def download(
        self,
        info: MediaInfo,
        output: str = "%(title)s-%(id)s.%(ext)s",
        format_spec: str = "best",
        overwrite: bool = False,
        progress: ProgressCallback | None = None,
        merge: bool = True,
    ) -> str:
        formats = select_formats(info, format_spec)
        if len(formats) == 1:
            fmt = formats[0]
            ext = "mp4" if fmt.protocol in {"hls", "dash"} else fmt.ext
            path = format_template(output, info, ext)
            if fmt.protocol in {"hls", "dash"}:
                return self._save_manifest(fmt, path, overwrite, progress)
            return self._save(fmt, path, overwrite=overwrite, progress=progress)
        if len(formats) == 2 and merge:
            return self._merge_download(info, formats, output, overwrite, progress)
        raise DownloadError("Select exactly one format, or two formats with merge enabled")

    # ---- internals -----------------------------------------------------
    def _merge_download(
        self,
        info: MediaInfo,
        formats: list[Format],
        output: str,
        overwrite: bool,
        progress: ProgressCallback | None,
    ) -> str:
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required to merge separate video/audio formats")
        video, audio = formats
        if video.is_audio_only:
            video, audio = audio, video
        directory = os.path.dirname(format_template(output, info, video.ext)) or "."
        os.makedirs(directory, exist_ok=True)
        temp_files: list[str] = []
        try:
            vpath = os.path.join(directory, f".nexdl-{info.id}-video.{video.ext}")
            apath = os.path.join(directory, f".nexdl-{info.id}-audio.{audio.ext}")
            temp_files.extend([vpath, apath])
            self._store(video, vpath, True, progress)
            self._store(audio, apath, True, progress)
            final = format_template(output, info, video.ext if not audio.is_audio_only else "mp4")
            if os.path.exists(final) and not overwrite:
                raise DownloadError(f"Output already exists: {final}")
            command = [
                self.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-i",
                vpath,
                "-i",
                apath,
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                final,
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0:
                raise MergeError(f"ffmpeg failed: {result.stderr.strip()}")
            return final
        finally:
            for path in temp_files:
                try:
                    os.remove(path)
                except OSError:
                    pass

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
            if self.http.supports_range(fmt.url, fmt.http_headers):
                start = os.path.getsize(part)
            else:
                os.remove(part)
        headers = dict(fmt.http_headers)
        try:
            with self.http.open(fmt.url, headers=headers, start=start) as response:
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
                        if not chunk:
                            continue
                        handle.write(chunk)
                        downloaded += len(chunk)
                        if progress:
                            elapsed = max(time.monotonic() - begun, 0.001)
                            progress(downloaded, total, (downloaded - start) / elapsed)
            if os.path.getsize(part) == 0:
                raise DownloadError(f"Downloaded file is empty: {fmt.url}")
            os.replace(part, path)
            return path
        except Exception:
            raise
        finally:
            if not os.path.exists(path) and os.path.exists(part):
                pass  # keep partial file so the user can resume

    def _save_manifest(
        self,
        fmt: Format,
        path: str,
        overwrite: bool = False,
        progress: ProgressCallback | None = None,
    ) -> str:
        """Download an HLS playlist segment-by-segment, then remux with ffmpeg.

        Fetching segments ourselves (instead of handing the URL to ffmpeg)
        keeps API-style headers such as Referer under our control — many CDNs
        reject ffmpeg's default HTTP headers.
        """
        if fmt.ext == "mpd" or fmt.protocol == "dash":
            raise DownloadError(
                "DASH manifests are not downloaded directly; select a progressive "
                "format or an HLS variant instead"
            )
        if os.path.exists(path) and not overwrite:
            raise DownloadError(f"Output already exists: {path} (use overwrite=True)")
        headers = dict(fmt.http_headers)
        try:
            master = self.http.get_text(fmt.url, headers=headers)
        except Exception as exc:
            raise DownloadError(f"Could not fetch HLS playlist: {exc}") from exc

        # A separate audio rendition cannot be concatenated with video segments.
        # Fail loudly instead of producing a silent file.
        for line in master.splitlines():
            if (
                line.startswith("#EXT-X-MEDIA")
                and re.search(r"TYPE\s*=\s*AUDIO", line, re.I)
                and re.search(r"URI\s*=", line, re.I)
            ):
                raise DownloadError(
                    "HLS master playlist has a separate audio rendition; "
                    "NexDL cannot merge it yet. Select a progressive format or "
                    "an HLS variant whose audio is in-band."
                )

        variants = parse_m3u8_master(master, fmt.url)
        if variants:
            chosen = max(variants, key=lambda item: item.get("tbr") or 0)
            playlist_url = chosen["url"]
            try:
                master = self.http.get_text(playlist_url, headers=headers)
            except Exception as exc:
                raise DownloadError(f"Could not fetch HLS variant: {exc}") from exc
        else:
            playlist_url = fmt.url

        if "#EXT-X-KEY" in master:
            raise DownloadError("Encrypted HLS playlists are not supported yet")

        segment_urls: list[str] = []
        for line in master.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                match = re.match(r"#EXT-X-MAP:.*?URI=\"([^\"]+)\"", line)
                if match:
                    segment_urls.append(urllib.parse.urljoin(playlist_url, match.group(1)))
                continue
            segment_urls.append(urllib.parse.urljoin(playlist_url, line))
        if not segment_urls:
            raise DownloadError("HLS playlist contains no segments")

        part = path + ".part"
        begun = time.monotonic()
        downloaded = 0
        try:
            with open(part, "wb") as handle:
                for index, segment_url in enumerate(segment_urls, 1):
                    try:
                        with self.http.open(segment_url, headers=headers) as response:
                            if response.status >= 400:
                                raise DownloadError(f"HTTP {response.status} for segment {index}")
                            for chunk in response.iter_content(self.chunk_size):
                                if not chunk:
                                    continue
                                handle.write(chunk)
                                downloaded += len(chunk)
                                if progress:
                                    elapsed = max(time.monotonic() - begun, 0.001)
                                    progress(downloaded, None, downloaded / elapsed)
                    except DownloadError:
                        raise
                    except Exception as exc:
                        raise DownloadError(f"Segment {index}/{len(segment_urls)} failed: {exc}") from exc
            if os.path.getsize(part) == 0:
                raise DownloadError("HLS download produced an empty file")
            if self.ffmpeg and shutil.which(self.ffmpeg):
                command = [
                    self.ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    part,
                    "-c",
                    "copy",
                    "-bsf:a",
                    "aac_adtstoasc",
                    path,
                ]
                result = subprocess.run(command, capture_output=True, text=True)
                if result.returncode != 0:
                    raise DownloadError(f"ffmpeg remux failed: {result.stderr.strip()}")
                os.remove(part)
            else:
                os.replace(part, path)
            return path
        except Exception:
            if os.path.exists(part) and os.path.exists(path):
                os.remove(part)
            raise
