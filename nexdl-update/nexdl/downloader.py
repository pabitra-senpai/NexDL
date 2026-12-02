"""Format selection and media downloading (plain HTTP, HLS/DASH via ffmpeg)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
import urllib.parse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Any, Callable

from .exceptions import DownloadError, ExtractorError, MergeError, NetworkError
from .models import Format, MediaInfo
from .networking import HttpClient
from .utils import (
    format_template,
    parse_m3u8_master,
    parse_m3u8_media,
    parse_mpd,
    sanitize_filename,
)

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


class Downloader:
    def __init__(
        self,
        http: HttpClient | None = None,
        ffmpeg: str | None = "ffmpeg",
        chunk_size: int = 64 * 1024,
        max_workers: int = 1,
        cancel_check: Callable[[], bool] | None = None,
        segment_retries: int = 2,
    ) -> None:
        self.http = http or HttpClient()
        self.ffmpeg = ffmpeg
        self.chunk_size = chunk_size
        self.max_workers = max(1, max_workers)
        self.cancel_check = cancel_check
        self.segment_retries = max(0, segment_retries)

    def _cancelled(self) -> bool:
        if self.cancel_check is None:
            return False
        try:
            return bool(self.cancel_check())
        except Exception:
            return False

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
            except Exception as exc:
                last = exc
                if attempt < self.segment_retries:
                    time.sleep(0.25 * (attempt + 1))
        raise DownloadError(
            f"{name} failed after {self.segment_retries + 1} attempts: {last}"
        ) from last

    def _open_segment(self, url: str, headers: dict[str, str], index: int) -> Any:
        """Open one segment with retry; the stream body stays incremental."""
        return self._with_retry(
            lambda: self.http.open(url, headers=headers), f"Segment {index}"
        )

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
    ) -> str:
        formats = select_formats(info, format_spec)
        if len(formats) == 1:
            fmt = formats[0]
            ext = "mp4" if fmt.protocol in {"hls", "dash"} else fmt.ext
            path = format_template(output, info, ext)
            if fmt.protocol in {"hls", "dash"}:
                path = self._save_manifest(fmt, path, overwrite, progress)
            else:
                path = self._save(fmt, path, overwrite=overwrite, progress=progress)
        elif len(formats) == 2 and merge:
            path = self._merge_download(info, formats, output, overwrite, progress)
        else:
            raise DownloadError(
                "Select exactly one format, or two formats with merge enabled"
            )
        if subtitles and info.subtitles:
            self._save_subtitles(info, path, sub_langs, sub_format)
        return path

    def _save_subtitles(
        self,
        info: MediaInfo,
        path: str,
        languages: list[str] | None = None,
        sub_format: str = "vtt",
    ) -> list[str]:
        """Write available subtitle tracks next to the downloaded media."""
        base = path.rpartition(".")[0] or path
        written: list[str] = []
        for lang, entries in info.subtitles.items():
            if languages is not None and "all" not in languages and lang not in languages:
                continue
            entry = next((e for e in entries if e.get("ext") == sub_format), None)
            if entry is None:
                entry = entries[0] if entries else None
            url = str(entry.get("url") or "") if entry else ""
            if not url:
                continue
            target = f"{base}.{sanitize_filename(lang, 40)}.{sub_format}"
            try:
                text = self.http.get_text(
                    url, headers={"Accept": "text/vtt,text/plain,*/*"}
                )
            except Exception:
                continue
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(text)
            written.append(target)
        return written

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
            complete = False
            try:
                head = self.http.head(fmt.url, headers=fmt.http_headers)
                expected = int(head.headers.get("content-length") or 0) or None
                if expected and os.path.getsize(part) >= expected:
                    complete = True
            except Exception:
                pass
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

    def _playlist_segments(self, url: str, headers: dict[str, str]) -> list[dict[str, Any]]:
        """Resolve a media playlist into segment descriptors (init first)."""
        try:
            text = self.http.get_text(url, headers=headers)
        except Exception as exc:
            raise DownloadError(f"Could not fetch HLS playlist: {exc}") from exc
        if "#EXT-X-KEY" in text:
            raise DownloadError("Encrypted HLS playlists are not supported yet")

        variants = parse_m3u8_master(text, url)
        if variants:
            chosen = max(variants, key=lambda item: item.get("tbr") or 0)
            url = chosen["url"]
            try:
                text = self.http.get_text(url, headers=headers)
            except Exception as exc:
                raise DownloadError(f"Could not fetch HLS variant: {exc}") from exc
            if "#EXT-X-KEY" in text:
                raise DownloadError("Encrypted HLS playlists are not supported yet")

        segments: list[dict[str, Any]] = []
        init_url: str | None = None
        pending_range: str | None = None
        last_offset = 0
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("#EXT-X-MAP"):
                match = re.search(r'URI="([^"]+)"', line)
                if match:
                    init_url = urllib.parse.urljoin(url, match.group(1))
                continue
            if line.startswith("#"):
                byte_range = re.match(r"#EXT-X-BYTERANGE:(\d+)(?:@(\d+))?", line)
                if byte_range:
                    length = int(byte_range.group(1))
                    offset = int(byte_range.group(2)) if byte_range.group(2) else last_offset
                    pending_range = f"bytes={offset}-{offset + length - 1}"
                    last_offset = offset + length
                continue
            segments.append({"url": urllib.parse.urljoin(url, line), "range": pending_range})
            pending_range = None
        if init_url:
            segments.insert(0, {"url": init_url, "range": None})
        if not segments:
            raise DownloadError("HLS playlist contains no segments")
        return segments

    def _fetch_segment(
        self, segment: dict[str, Any], headers: dict[str, str], index: int
    ) -> bytes:
        """Fetch one segment into memory (used by concurrent downloads)."""
        seg_headers = dict(headers)
        if segment.get("range"):
            seg_headers["Range"] = segment["range"]
        try:
            with self._open_segment(segment["url"], seg_headers, index) as response:
                if response.status >= 400:
                    raise DownloadError(f"HTTP {response.status} for segment {index}")
                if segment.get("range") and response.status != 206:
                    raise DownloadError(f"Server ignored Range for segment {index}")
                limit: int | None = None
                if segment.get("range"):
                    first, last = segment["range"][6:].split("-", 1)
                    limit = int(last) - int(first) + 1
                data = bytearray()
                for chunk in response.iter_content(self.chunk_size):
                    if not chunk:
                        continue
                    if limit is not None:
                        chunk = chunk[: limit - len(data)]
                        if not chunk:
                            break
                    data.extend(chunk)
                return bytes(data)
        except DownloadError:
            raise
        except Exception as exc:
            raise DownloadError(f"Segment {index} failed: {exc}") from exc

    def _write_segments(
        self,
        segments: list[dict[str, Any]],
        handle: Any,
        headers: dict[str, str],
        progress: ProgressCallback | None,
        begun: float,
        counter: list[int],
    ) -> None:
        """Write segments to an open file, honouring byte ranges."""
        if self.max_workers > 1 and len(segments) > 1:
            # Bound in-flight work: at most 2 * max_workers segments are held
            # in memory, while results are still written in playlist order.
            window = max(1, self.max_workers * 2)
            iterator = iter(enumerate(segments, 1))
            pending: dict[int, bytes] = {}
            in_flight: dict[Any, int] = {}
            next_index = 1
            with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
                def submit_next() -> None:
                    try:
                        index, segment = next(iterator)
                    except StopIteration:
                        return
                    future = pool.submit(self._fetch_segment, segment, headers, index)
                    in_flight[future] = index

                for _ in range(min(window, len(segments))):
                    submit_next()
                while in_flight:
                    if self._cancelled():
                        raise DownloadError("Download cancelled")
                    done, _ = wait(in_flight, return_when=FIRST_COMPLETED)
                    for future in done:
                        index = in_flight.pop(future)
                        pending[index] = future.result()
                    while next_index in pending:
                        data = pending.pop(next_index)
                        handle.write(data)
                        counter[0] += len(data)
                        if progress:
                            elapsed = max(time.monotonic() - begun, 0.001)
                            progress(counter[0], None, counter[0] / elapsed)
                        next_index += 1
                        submit_next()
            return
        for index, segment in enumerate(segments, 1):
            seg_headers = dict(headers)
            if segment.get("range"):
                seg_headers["Range"] = segment["range"]
            try:
                with self._open_segment(segment["url"], seg_headers, index) as response:
                    if response.status >= 400:
                        raise DownloadError(f"HTTP {response.status} for segment {index}")
                    if segment.get("range") and response.status != 206:
                        raise DownloadError(f"Server ignored Range for segment {index}")
                    limit: int | None = None
                    if segment.get("range"):
                        first, last = segment["range"][6:].split("-", 1)
                        limit = int(last) - int(first) + 1
                    written = 0
                    for chunk in response.iter_content(self.chunk_size):
                        if self._cancelled():
                            raise DownloadError("Download cancelled")
                        if not chunk:
                            continue
                        if limit is not None:
                            chunk = chunk[: limit - written]
                            if not chunk:
                                break
                            written += len(chunk)
                        handle.write(chunk)
                        counter[0] += len(chunk)
                        if progress:
                            elapsed = max(time.monotonic() - begun, 0.001)
                            progress(counter[0], None, counter[0] / elapsed)
            except DownloadError:
                raise
            except Exception as exc:
                raise DownloadError(f"Segment {index}/{len(segments)} failed: {exc}") from exc

    @staticmethod
    def _aac_filter(codec: str | None) -> bool:
        """Apply aac_adtstoasc only when the audio codec is AAC (or unknown)."""
        if not codec or codec.lower() == "none":
            return True
        lowered = codec.lower()
        return "aac" in lowered or "mp4a" in lowered

    def _remux_or_save(
        self,
        parts: list[str],
        path: str,
        overwrite: bool,
        *,
        audio_index: int | None = None,
        aac_filter: bool = True,
    ) -> str:
        """Remux one or two part files into the final output."""
        if os.path.exists(path) and not overwrite:
            raise DownloadError(f"Output already exists: {path} (use overwrite=True)")
        if not (self.ffmpeg and shutil.which(self.ffmpeg)):
            if audio_index is not None or len(parts) > 1:
                raise MergeError("ffmpeg is required to merge separate audio/video streams")
            os.replace(parts[0], path)
            return path
        command = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y"]
        for part in parts:
            command.extend(["-i", part])
        command.extend(["-c", "copy", "-movflags", "+faststart"])
        if audio_index is not None and aac_filter:
            command.extend(["-bsf:a", "aac_adtstoasc"])
        command.append(path)
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0:
            raise MergeError(f"ffmpeg failed: {result.stderr.strip()}")
        for part in parts:
            try:
                os.remove(part)
            except OSError:
                pass
        return path

    def _save_manifest(
        self,
        fmt: Format,
        path: str,
        overwrite: bool = False,
        progress: ProgressCallback | None = None,
    ) -> str:
        """Download an HLS/DASH manifest segment-by-segment, then remux."""
        if os.path.exists(path) and not overwrite:
            raise DownloadError(f"Output already exists: {path} (use overwrite=True)")
        headers = dict(fmt.http_headers)
        if fmt.protocol == "dash" or fmt.ext == "mpd":
            return self._save_dash(fmt, path, overwrite, progress)

        try:
            master = self.http.get_text(fmt.url, headers=headers)
        except Exception as exc:
            raise DownloadError(f"Could not fetch HLS playlist: {exc}") from exc

        audio_renditions = [
            item for item in parse_m3u8_media(master, fmt.url)
            if item["type"] == "AUDIO"
        ]
        audio = next(
            (item for item in audio_renditions if item["default"]),
            audio_renditions[0] if audio_renditions else None,
        )
        variants = parse_m3u8_master(master, fmt.url)
        if variants:
            matching = [
                item for item in variants
                if audio and item.get("audio_group") == audio["group_id"]
            ]
            chosen = max(matching or variants, key=lambda item: item.get("tbr") or 0)
            video_url = chosen["url"]
        else:
            video_url = fmt.url

        video_segments = self._playlist_segments(video_url, headers)
        audio_segments = self._playlist_segments(audio["url"], headers) if audio else None
        if audio_segments and not (self.ffmpeg and shutil.which(self.ffmpeg)):
            raise MergeError("ffmpeg is required to merge a separate HLS audio rendition")

        part = path + ".part"
        apart = path + ".audio.part"
        begun = time.monotonic()
        counter = [0]
        try:
            with open(part, "wb") as handle:
                self._write_segments(video_segments, handle, headers, progress, begun, counter)
            if audio_segments:
                with open(apart, "wb") as handle:
                    self._write_segments(audio_segments, handle, headers, progress, begun, counter)
                return self._remux_or_save(
                    [part, apart], path, overwrite,
                    audio_index=1, aac_filter=self._aac_filter(fmt.acodec),
                )
            return self._remux_or_save([part], path, overwrite)
        finally:
            for temporary in (part, apart):
                if os.path.exists(temporary):
                    try:
                        os.remove(temporary)
                    except OSError:
                        pass

    def _save_dash(
        self,
        fmt: Format,
        path: str,
        overwrite: bool,
        progress: ProgressCallback | None,
    ) -> str:
        """Download DASH segments (BaseURL/SegmentTemplate/SegmentList)."""
        headers = dict(fmt.http_headers)
        try:
            manifest = self.http.get_text(fmt.url, headers=headers)
        except Exception as exc:
            raise DownloadError(f"Could not fetch DASH manifest: {exc}") from exc
        entries = parse_mpd(manifest, fmt.url)
        if not entries:
            raise DownloadError("DASH manifest contains no representations")

        if fmt.segment_urls:
            video: dict[str, Any] | None = dict(fmt.__dict__)
            audio: dict[str, Any] | None = None
        else:
            best = lambda items: max(items, key=lambda item: item.get("tbr") or 0) if items else None
            videos = [item for item in entries if item.get("vcodec") not in (None, "", "none")]
            audios = [
                item for item in entries
                if item.get("vcodec") in (None, "", "none")
                and item.get("acodec") not in (None, "", "none")
            ]
            video = best(videos)
            audio = best(audios)
            if video is None and audio is not None:
                video, audio = audio, None
        if not video or not video.get("segment_urls"):
            raise DownloadError("DASH representation has no downloadable segments")
        if audio and not audio.get("segment_urls"):
            audio = None

        part = path + ".part"
        apart = path + ".audio.part"
        begun = time.monotonic()
        counter = [0]

        def fetch(entry: dict[str, Any], filename: str) -> None:
            descriptors: list[dict[str, Any]] = []
            if entry.get("init_url"):
                descriptors.append({"url": entry["init_url"], "range": None})
            descriptors.extend(
                {"url": segment_url, "range": None}
                for segment_url in entry["segment_urls"]
            )
            with open(filename, "wb") as handle:
                self._write_segments(descriptors, handle, headers, progress, begun, counter)

        try:
            fetch(video, part)
            if audio:
                fetch(audio, apart)
                return self._remux_or_save(
                    [part, apart], path, overwrite,
                    audio_index=1, aac_filter=self._aac_filter(audio.get("acodec")),
                )
            return self._remux_or_save([part], path, overwrite)
        finally:
            for temporary in (part, apart):
                if os.path.exists(temporary):
                    try:
                        os.remove(temporary)
                    except OSError:
                        pass
