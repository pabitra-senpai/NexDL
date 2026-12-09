"""DASH manifest parsing and segment transfer."""

from __future__ import annotations

import os
import re
import time
from typing import TYPE_CHECKING, Any

from ..exceptions import DownloadError, NetworkError
from ..models import Format
from ..utils import is_dash_live, parse_mpd
from .types import ProgressCallback

if TYPE_CHECKING:
    from ..networking import HttpClient


class DashMixin:
    if TYPE_CHECKING:
        # Provided by Downloader / the other mixins (type-checking only).
        http: HttpClient
        live_duration: float | None
        live_poll: float

        def _cancelled(self) -> bool: ...
        def _write_segments(
            self,
            segments: list[dict[str, Any]],
            handle: Any,
            headers: dict[str, str],
            progress: ProgressCallback | None,
            begun: float,
            counter: list[int],
        ) -> None: ...
        def _remux_or_save(
            self,
            parts: list[str],
            path: str,
            overwrite: bool,
            *,
            audio_index: int | None = None,
            aac_filter: bool = True,
        ) -> str: ...
        @staticmethod
        def _aac_filter(codec: str | None) -> bool: ...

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

                    for entry, seen, handle, is_audio, _init_flag in (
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
