"""Format selection and media downloading (plain HTTP, HLS/DASH via ffmpeg)."""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import nullcontext
from typing import Any, Callable

from .exceptions import DownloadError, ExtractorError, MergeError, NetworkError
from .models import Format, MediaInfo
from .networking import HttpClient
from .utils import (
    determine_ext,
    format_template,
    hls_target_duration,
    is_dash_live,
    is_hls_live,
    parse_m3u8_master,
    parse_m3u8_media,
    parse_mpd,
    sanitize_filename,
)

ProgressCallback = Callable[[int, int | None, float], None]
DecryptCallback = Callable[[bytes, dict[str, str]], bytes]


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


class Downloader:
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

    @staticmethod
    def _parse_key_attrs(line: str) -> dict[str, str]:
        """Parse the attribute list of an #EXT-X-KEY tag."""
        attrs: dict[str, str] = {}
        for key, value in re.findall(r'([A-Z0-9-]+)=("[^"]*"|[^,]+)', line):
            attrs[key] = value.strip('"')
        return attrs

    def _decrypt_segment(self, data: bytes, segment: dict[str, Any]) -> bytes:
        key = segment.get("key")
        if not key:
            return data
        if self.decrypt_segment is not None:
            try:
                return self.decrypt_segment(data, key) or b""
            except DownloadError:
                raise
            except (NetworkError, ValueError, TypeError, OSError) as exc:
                raise DownloadError(f"Segment decryption failed: {exc}") from exc
        # Default AES-128-CBC support for plain (non-DRM) HLS streams.
        method = str(key.get("METHOD", "")).upper()
        if method == "AES-128":
            try:
                from .cookies import cbc_decrypt

                raw_key = self.hls_key
                if raw_key is None:
                    uri = key.get("URI")
                    if not uri:
                        raise DownloadError("AES-128 key tag has no URI")
                    raw_key = self.http.get(uri).content
                    if len(raw_key) not in (16, 24, 32):
                        raise DownloadError("Invalid AES key length")
                    self.hls_key = raw_key
                iv = self.hls_iv
                if iv is None:
                    raw_iv = key.get("IV")
                    if raw_iv:
                        text = str(raw_iv).lower().removeprefix("0x")
                        iv = bytes.fromhex(text)
                    else:
                        # Media Sequence number is the default IV for HLS.
                        iv = int(key.get("_sequence", 0)).to_bytes(16, "big")
                    if len(iv) != 16:
                        raise DownloadError("Invalid AES IV length")
                    self.hls_iv = iv
                return cbc_decrypt(raw_key, iv, data)
            except DownloadError:
                raise
            except (NetworkError, ValueError, KeyError, IndexError, OSError) as exc:
                raise DownloadError(f"AES-128 segment decryption failed: {exc}") from exc
        raise DownloadError(
            "Encrypted HLS needs decrypt_segment(data, key_attrs) -> bytes"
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
        used: dict[str, int] = {}
        for lang, entries in info.subtitles.items():
            if (
                languages is not None
                and "all" not in languages
                and not any(
                    lang == wanted or lang.startswith(wanted + "-")
                    for wanted in languages
                )
            ):
                continue
            lang_key = sanitize_filename(lang, 40) or "subs"
            matching = [e for e in entries if e.get("ext") == sub_format] or list(entries)
            for entry in matching:
                url = str(entry.get("url") or "") if entry else ""
                if not url:
                    continue
                used[lang_key] = used.get(lang_key, 0) + 1
                suffix = "" if used[lang_key] == 1 else f".{used[lang_key]}"
                target = f"{base}.{lang_key}{suffix}.{sub_format}"
                try:
                    text = self.http.get_text(
                        url, headers={"Accept": "text/vtt,text/plain,*/*"}
                    )
                except (NetworkError, OSError, ValueError) as exc:
                    self.http._log(f"subtitle fetch failed: {exc}")
                    continue
                with open(target, "w", encoding="utf-8") as handle:
                    handle.write(text)
                written.append(target)
        return written

    def _write_sidecars(
        self,
        info: MediaInfo,
        path: str,
        info_json: bool,
        thumbnail: bool,
        description: bool,
    ) -> list[str]:
        """Write metadata sidecars next to the media file."""
        base = path.rpartition(".")[0] or path
        written: list[str] = []
        if info_json:
            target = base + ".info.json"
            with open(target, "w", encoding="utf-8") as handle:
                json.dump(info.to_dict(), handle, indent=2, ensure_ascii=False)
            written.append(target)
        if description and info.description:
            target = base + ".description"
            with open(target, "w", encoding="utf-8") as handle:
                handle.write(info.description)
            written.append(target)
        if thumbnail and info.thumbnail:
            try:
                data = self.http.get(info.thumbnail).content
            except (NetworkError, OSError, ValueError) as exc:
                self.http._log(f"thumbnail fetch failed: {exc}")
                data = b""
            if data:
                target = base + "." + determine_ext(info.thumbnail)
                with open(target, "wb") as handle:
                    handle.write(data)
                written.append(target)
        return written

    def _ffmpeg(self, command: list[str], target: str) -> None:
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 or not os.path.exists(target):
            raise MergeError(f"ffmpeg failed: {result.stderr.strip()}")

    @staticmethod
    def _temp_path(path: str, suffix: str) -> str:
        base, dot, ext = path.rpartition(".")
        return f"{base}.{suffix}.{ext}" if dot else f"{path}.{suffix}"

    def _postprocess(
        self,
        info: MediaInfo,
        path: str,
        add_metadata: bool,
        embed_thumbnail: bool,
        convert_format: str | None,
    ) -> str:
        """Optional ffmpeg passes: metadata/chapters, thumbnail and convert."""
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required for post-processing")
        current = path

        if add_metadata:
            target = self._temp_path(current, "meta")
            meta_path = target + ".ffmeta"
            clean = lambda value: str(value or "").replace("\n", " ").replace("\\", "\\\\")
            lines = [
                ";FFMETADATA1",
                f"title={clean(info.title)}",
                f"artist={clean(info.uploader)}",
            ]
            if info.timestamp:
                lines.append(f"date={info.timestamp}")
            for chapter in info.chapters:
                start = int(chapter.get("start_time") or 0)
                end = int(chapter.get("end_time") or start + 1)
                lines.extend(
                    [
                        "[CHAPTER]",
                        "TIMEBASE=1/1",
                        f"START={start}",
                        f"END={max(end, start + 1)}",
                        f"title={clean(chapter.get('title'))}",
                    ]
                )
            with open(meta_path, "w", encoding="utf-8") as handle:
                handle.write("\n".join(lines) + "\n")
            try:
                self._ffmpeg(
                    [
                        self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", current, "-i", meta_path,
                        "-map_metadata", "0", "-map_chapters", "1",
                        "-c", "copy", target,
                    ],
                    target,
                )
                os.replace(target, current)
            finally:
                if os.path.exists(meta_path):
                    os.remove(meta_path)
                if os.path.exists(target):
                    os.remove(target)

        if embed_thumbnail and info.thumbnail:
            target = self._temp_path(current, "thumb")
            thumb_path = target + "." + determine_ext(info.thumbnail)
            try:
                data = self.http.get(info.thumbnail).content
            except (NetworkError, OSError, ValueError) as exc:
                self.http._log(f"thumbnail fetch failed: {exc}")
                data = b""
            if not data:
                raise MergeError("Could not fetch thumbnail for embedding")
            with open(thumb_path, "wb") as handle:
                handle.write(data)
            try:
                self._ffmpeg(
                    [
                        self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                        "-i", current, "-i", thumb_path,
                        "-map", "0", "-map", "1", "-c", "copy",
                        "-disposition:v:1", "attached_pic", target,
                    ],
                    target,
                )
                os.replace(target, current)
            finally:
                if os.path.exists(thumb_path):
                    os.remove(thumb_path)
                if os.path.exists(target):
                    os.remove(target)

        if convert_format:
            base, _, _ = current.rpartition(".")
            target = (base or current) + "." + convert_format.lstrip(".")
            if target == current:
                return current
            command = [
                self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", current, "-c", "copy", target,
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0 or not os.path.exists(target):
                command = [
                    self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", current, target,
                ]
                self._ffmpeg(command, target)
            if current != target and os.path.exists(current):
                os.remove(current)
            current = target
        return current

    def _extract_audio(self, path: str, audio_format: str) -> str:
        """Extract the audio stream from ``path`` using ffmpeg."""
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required for --extract-audio")
        base, _, _ = path.rpartition(".")
        target = (base or path) + "." + audio_format.lstrip(".")
        if target == path:
            return path
        command = [
            self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", path, "-vn", "-acodec", "copy", target,
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 or not os.path.exists(target):
            # Fallback: re-encode if stream copy is not supported
            command = [
                self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                "-i", path, "-vn", target,
            ]
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0 or not os.path.exists(target):
                raise MergeError(f"ffmpeg audio extraction failed: {result.stderr.strip()}")
        if os.path.exists(path) and path != target:
            os.remove(path)
        return target

    def _embed_subtitles(self, info: MediaInfo, path: str) -> str:
        """Embed available subtitle tracks into the video with ffmpeg."""
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required for --embed-subs")
        if not info.subtitles:
            return path
        import tempfile

        base, _, _ = path.rpartition(".")
        target = (base or path) + ".embedded.mp4"
        inputs = [path]
        command = [self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", path]
        sub_files: list[str] = []
        try:
            stream_index = 0
            for lang in sorted(info.subtitles):
                for entry in info.subtitles[lang]:
                    sub_url = str(entry.get("url") or "")
                    if not sub_url:
                        continue
                    try:
                        text = self.http.get_text(
                            sub_url, headers={"Accept": "text/vtt,text/plain,*/*"}
                        )
                    except (NetworkError, OSError, ValueError) as exc:
                        self.http._log(f"subtitle fetch failed: {exc}")
                        continue
                    sub_fd, sub_path = tempfile.mkstemp(suffix=".vtt")
                    with os.fdopen(sub_fd, "w", encoding="utf-8") as handle:
                        handle.write(text)
                    sub_files.append(sub_path)
                    command.extend(["-i", sub_path])
                    command.extend(["-c:s", "mov_text"])
                    stream_index += 1
            if stream_index == 0:
                return path
            command.extend(["-c", "copy", "-map", "0"])
            for i in range(stream_index):
                command.extend(["-map", f"{i + 1}"])
            command.append(target)
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode != 0 or not os.path.exists(target):
                raise MergeError(f"ffmpeg subtitle embedding failed: {result.stderr.strip()}")
            if os.path.exists(path) and path != target:
                os.remove(path)
            return target
        finally:
            for sub_path in sub_files:
                try:
                    os.remove(sub_path)
                except OSError:
                    pass

    def _split_chapters(self, info: MediaInfo, path: str) -> str:
        """Split the downloaded video into separate files by chapter."""
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError("ffmpeg is required for --split-chapters")
        if not info.chapters:
            return path
        import tempfile

        base, _, _ = path.rpartition(".")
        directory = os.path.dirname(path) or "."
        results: list[str] = []
        try:
            for index, chapter in enumerate(info.chapters, 1):
                start = int(chapter.get("start_time") or 0)
                end = chapter.get("end_time")
                title = str(chapter.get("title") or f"chapter-{index}")
                safe_title = sanitize_filename(title, 80) or f"chapter-{index}"
                target = os.path.join(directory, f"{base}.{safe_title}.mp4")
                command = [
                    self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                    "-i", path, "-ss", str(start),
                ]
                if end is not None:
                    command.extend(["-to", str(int(end))])
                command.extend(["-c", "copy", target])
                result = subprocess.run(command, capture_output=True, text=True)
                if result.returncode != 0 or not os.path.exists(target):
                    raise MergeError(f"ffmpeg chapter split failed: {result.stderr.strip()}")
                results.append(target)
            if results and os.path.exists(path):
                os.remove(path)
            return results[0] if results else path
        finally:
            pass

    # ---- internals -----------------------------------------------------
    def _merge_download(
        self,
        info: MediaInfo,
        formats: list[Format],
        output: str,
        overwrite: bool,
        progress: ProgressCallback | None,
        autonumber: int | None = None,
    ) -> str:
        if not self.ffmpeg or not shutil.which(self.ffmpeg):
            raise MergeError(
                "ffmpeg is required to merge separate video/audio formats. "
                "Install it (e.g. 'pkg install ffmpeg' on Termux, "
                "'apt install ffmpeg' on Debian/Ubuntu, 'brew install ffmpeg' on macOS) "
                "or use --no-merge to keep streams separate."
            )
        video, audio = formats
        if video.is_audio_only:
            video, audio = audio, video
        directory = os.path.dirname(
            format_template(output, info, video.ext, autonumber=autonumber)
        ) or "."
        os.makedirs(directory, exist_ok=True)
        temp_files: list[str] = []
        try:
            vpath = os.path.join(directory, f".nexdl-{info.id}-video.{video.ext}")
            apath = os.path.join(directory, f".nexdl-{info.id}-audio.{audio.ext}")
            temp_files.extend([vpath, apath])
            self._store(video, vpath, True, progress)
            self._store(audio, apath, True, progress)
            final = format_template(
                output,
                info,
                video.ext if not audio.is_audio_only else "mp4",
                autonumber=autonumber,
            )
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
            ]
            if self._aac_filter(audio.acodec):
                command.extend(["-bsf:a", "aac_adtstoasc"])
            command.append(final)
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

    def _playlist_segments(
        self, url: str, headers: dict[str, str], text: str | None = None
    ) -> list[dict[str, Any]]:
        """Resolve a media playlist into segment descriptors (init first)."""
        if text is None:
            try:
                text = self.http.get_text(url, headers=headers)
            except (NetworkError, OSError, ValueError) as exc:
                raise DownloadError(f"Could not fetch HLS playlist: {exc}") from exc

        variants = parse_m3u8_master(text, url)
        if variants:
            chosen = max(variants, key=lambda item: item.get("tbr") or 0)
            url = chosen["url"]
            try:
                text = self.http.get_text(url, headers=headers)
            except (NetworkError, OSError, ValueError) as exc:
                raise DownloadError(f"Could not fetch HLS variant: {exc}") from exc

        segments: list[dict[str, Any]] = []
        init_url: str | None = None
        pending_range: str | None = None
        pending_key: dict[str, str] | None = None
        pending_duration: float | None = None
        sequence = 0
        last_offset = 0
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            if line.startswith("#EXTINF:"):
                match = re.match(r"#EXTINF:(\d+(?:\.\d+)?)", line)
                pending_duration = float(match.group(1)) if match else None
                continue
            if line.startswith("#EXT-X-MEDIA-SEQUENCE"):
                sequence = int((line.split(":", 1)[1] or "0").strip() or 0)
                continue
            if line.startswith("#EXT-X-KEY"):
                attrs = self._parse_key_attrs(line)
                method = attrs.get("METHOD", "").upper()
                if method == "NONE":
                    pending_key = None
                elif method == "AES-128":
                    if not attrs.get("URI"):
                        raise DownloadError("AES-128 key tag has no URI")
                    attrs["URI"] = urllib.parse.urljoin(url, attrs["URI"])
                    attrs["_sequence"] = str(sequence)
                    pending_key = attrs
                elif method == "SAMPLE-AES":
                    raise DownloadError(
                        "SAMPLE-AES encrypted HLS is not supported "
                        "(DRM-like); NexDL does not bypass DRM."
                    )
                else:
                    raise DownloadError(f"Unsupported HLS key method: {method}")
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
            segments.append(
                {
                    "url": urllib.parse.urljoin(url, line),
                    "range": pending_range,
                    "key": pending_key,
                    "duration": pending_duration,
                }
            )
            pending_range = None
            pending_duration = None
        if init_url:
            segments.insert(0, {"url": init_url, "range": None, "key": None})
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
                return self._decrypt_segment(bytes(data), segment)
        except DownloadError:
            raise
        except (NetworkError, OSError, ValueError, http.client.HTTPException) as exc:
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
                        self._throttle(len(data))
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
                    buffer = bytearray()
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
                        if segment.get("key"):
                            buffer.extend(chunk)
                            continue
                        handle.write(chunk)
                        counter[0] += len(chunk)
                        self._throttle(len(chunk))
                        if progress:
                            elapsed = max(time.monotonic() - begun, 0.001)
                            progress(counter[0], None, counter[0] / elapsed)
                    if buffer:
                        payload = self._decrypt_segment(bytes(buffer), segment)
                        handle.write(payload)
                        counter[0] += len(payload)
                        if progress:
                            elapsed = max(time.monotonic() - begun, 0.001)
                            progress(counter[0], None, counter[0] / elapsed)
            except DownloadError:
                raise
            except (NetworkError, OSError, ValueError, http.client.HTTPException) as exc:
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

    def _save_live_hls(
        self,
        video_url: str,
        audio: dict[str, Any] | None,
        path: str,
        overwrite: bool,
        progress: ProgressCallback | None,
        headers: dict[str, str],
        fmt: Format,
    ) -> str:
        """Record a live HLS stream for ``live_duration`` seconds."""
        part = path + ".part"
        apart = path + ".audio.part"
        seen_video: set[str] = set()
        seen_audio: set[str] = set()
        recorded = [0.0]
        begun = time.monotonic()
        counter = [0]
        limit = float(self.live_duration or 0)
        deadline = begun + limit + self.live_poll * 20 + 30

        try:
            with open(part, "wb") as video_handle, (
                open(apart, "wb") if audio else nullcontext()
            ) as audio_handle:
                while True:
                    if self._cancelled() or time.monotonic() > deadline:
                        break
                    text = self.http.get_text(video_url, headers=headers)
                    segments = self._playlist_segments(video_url, headers, text=text)
                    fresh = [s for s in segments if s["url"] not in seen_video]
                    for segment in fresh:
                        seen_video.add(segment["url"])
                    if fresh:
                        self._write_segments(fresh, video_handle, headers, progress, begun, counter)
                        recorded[0] += sum(s.get("duration") or 0 for s in fresh)

                    if audio and audio_handle is not None:
                        atext = self.http.get_text(audio["url"], headers=headers)
                        asegments = self._playlist_segments(audio["url"], headers, text=atext)
                        afresh = [s for s in asegments if s["url"] not in seen_audio]
                        for segment in afresh:
                            seen_audio.add(segment["url"])
                        if afresh:
                            self._write_segments(afresh, audio_handle, headers, progress, begun, counter)

                    if recorded[0] >= limit or "#EXT-X-ENDLIST" in text:
                        break
                    time.sleep(self.live_poll)

            if audio:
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
        except (NetworkError, OSError, ValueError) as exc:
            raise DownloadError(f"Could not fetch HLS playlist: {exc}") from exc
        if self.decrypt_segment is None and "SAMPLE-AES" in master.upper():
            raise DownloadError(
                "This HLS stream uses SAMPLE-AES encryption (DRM-like). "
                "NexDL does not decrypt it."
            )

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
            pool = matching or variants
            chosen = None
            wanted_id = (fmt.format_id or "").strip()
            if wanted_id.startswith("variant-"):
                wanted_id = wanted_id[len("variant-"):]
            if wanted_id:
                chosen = next(
                    (item for item in pool if str(item.get("format_id")) == wanted_id),
                    None,
                )
            if chosen is None and fmt.height:
                with_height = [item for item in pool if item.get("height")]
                if with_height:
                    chosen = min(
                        with_height,
                        key=lambda item: abs(int(item["height"]) - int(fmt.height or 0)),
                    )
            if chosen is None and fmt.tbr:
                chosen = min(
                    pool, key=lambda item: abs(int(item.get("tbr") or 0) - int(fmt.tbr or 0))
                )
            if chosen is None:
                chosen = max(pool, key=lambda item: item.get("tbr") or 0)
            video_url = chosen["url"]
        else:
            video_url = fmt.url

        # Live streams: poll the media playlist and append newly published
        # segments until the requested duration has been recorded.
        if self.live_duration is not None and is_hls_live(master):
            return self._save_live_hls(
                video_url, audio, path, overwrite, progress, headers, fmt
            )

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

    def _save_live_dash(
        self,
        fmt: Format,
        path: str,
        overwrite: bool,
        progress: ProgressCallback | None,
        headers: dict[str, str],
    ) -> str:
        """Record a dynamic (live) DASH stream for ``live_duration`` seconds."""
        part = path + ".part"
        apart = path + ".audio.part"
        seen_video: set[str] = set()
        seen_audio: set[str] = set()
        begun = time.monotonic()
        counter = [0]
        limit = float(self.live_duration or 0)
        deadline = begun + limit + self.live_poll * 20 + 30
        recorded = [0.0]
        video_init_written = False
        audio_init_written = False

        def pick(entries: list[dict[str, Any]], want_audio: bool) -> dict[str, Any] | None:
            items = [
                item for item in entries
                if item.get("segment_urls") and (
                    item.get("vcodec") in (None, "", "none")
                ) == want_audio
            ]
            return max(items, key=lambda item: item.get("tbr") or 0) if items else None

        try:
            with open(part, "wb") as video_handle, open(apart, "wb") as audio_handle:
                while True:
                    if self._cancelled() or time.monotonic() > deadline:
                        break
                    manifest = self.http.get_text(fmt.url, headers=headers)
                    entries = parse_mpd(manifest, fmt.url)
                    video = pick(entries, False)
                    audio = pick(entries, True)

                    for entry, seen, handle, is_audio, init_flag in (
                        (video, seen_video, video_handle, False, video_init_written),
                        (audio, seen_audio, audio_handle, True, audio_init_written),
                    ):
                        if not entry:
                            continue
                        descriptors: list[dict[str, Any]] = []
                        init = entry.get("init_url")
                        if init:
                            if is_audio:
                                if not audio_init_written:
                                    descriptors.append({"url": init, "range": None})
                                    audio_init_written = True
                            elif not video_init_written:
                                descriptors.append({"url": init, "range": None})
                                video_init_written = True
                        fresh = [
                            {"url": url, "range": None}
                            for url in entry["segment_urls"]
                            if url not in seen
                        ]
                        for descriptor in fresh:
                            seen.add(descriptor["url"])
                        descriptors.extend(fresh)
                        if descriptors:
                            self._write_segments(descriptors, handle, headers, progress, begun, counter)

                    recorded[0] += self.live_poll
                    if recorded[0] >= limit:
                        break
                    time.sleep(self.live_poll)

            if audio_init_written:
                return self._remux_or_save(
                    [part, apart], path, overwrite,
                    audio_index=1, aac_filter=self._aac_filter(audio.get("acodec") if audio else None),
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
        except (NetworkError, OSError, ValueError) as exc:
            raise DownloadError(f"Could not fetch DASH manifest: {exc}") from exc
        if re.search(r"ContentProtection|Widevine|PlayReady|FairPlay", manifest, re.I):
            raise DownloadError(
                "This DASH stream is DRM-protected (Widevine/PlayReady/FairPlay). "
                "NexDL does not decrypt or bypass DRM."
            )
        entries = parse_mpd(manifest, fmt.url)
        if not entries:
            raise DownloadError("DASH manifest contains no representations")

        if fmt.segment_urls:
            video: dict[str, Any] | None = dict(fmt.__dict__)
            audio: dict[str, Any] | None = None
        else:
            def best(items: list[dict[str, Any]]) -> dict[str, Any] | None:
                return max(items, key=lambda item: item.get("tbr") or 0) if items else None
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

        if self.live_duration is not None and is_dash_live(manifest):
            return self._save_live_dash(
                fmt, path, overwrite, progress, headers
            )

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
