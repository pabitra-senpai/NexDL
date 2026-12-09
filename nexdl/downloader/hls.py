"""HLS playlist parsing, segment transfer and AES-128 decryption."""

from __future__ import annotations

import http.client
import os
import re
import shutil
import subprocess
import time
import urllib.parse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import nullcontext
from typing import TYPE_CHECKING, Any

from ..exceptions import DownloadError, MergeError, NetworkError
from ..models import Format
from ..utils import is_hls_live, parse_m3u8_master, parse_m3u8_media
from .types import DecryptCallback, ProgressCallback

if TYPE_CHECKING:
    from ..networking import HttpClient


class HlsMixin:
    if TYPE_CHECKING:
        # Provided by Downloader / the other mixins (type-checking only).
        http: HttpClient
        ffmpeg: str | None
        chunk_size: int
        max_workers: int
        decrypt_segment: DecryptCallback | None
        hls_key: bytes | None
        hls_iv: bytes | None
        live_duration: float | None
        live_poll: float

        def _cancelled(self) -> bool: ...
        def _throttle(self, n: int) -> None: ...
        def _open_segment(self, url: str, headers: dict[str, str], index: int) -> Any: ...
        def _save_dash(
            self,
            fmt: Format,
            path: str,
            overwrite: bool,
            progress: ProgressCallback | None,
        ) -> str: ...
        @staticmethod
        def _aac_filter(codec: str | None) -> bool: ...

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
                from ..cookies import cbc_decrypt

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
