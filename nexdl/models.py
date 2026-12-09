"""Data models returned by extractors and consumed by the downloader."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field, fields
from typing import Any


@dataclass
class Format:
    url: str
    format_id: str
    ext: str = "mp4"
    protocol: str = "https"  # https | hls | dash
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    tbr: int | None = None  # kbps
    vcodec: str | None = None
    acodec: str | None = None
    filesize: int | None = None
    format_note: str | None = None
    http_headers: dict[str, str] = field(default_factory=dict)
    source: str | None = None  # e.g. "youtube:android", "tiktok:api"
    segment_urls: list[str] = field(default_factory=list)  # DASH/HLS segment URLs
    init_url: str | None = None  # initialization segment (fMP4)
    sha256: str | None = None  # optional integrity check for progressive downloads

    @property
    def has_video(self) -> bool:
        return self.vcodec not in (None, "", "none")

    @property
    def has_audio(self) -> bool:
        return self.acodec not in (None, "", "none")

    @property
    def is_audio_only(self) -> bool:
        return self.has_audio and not self.has_video

    @property
    def is_video_only(self) -> bool:
        return self.has_video and not self.has_audio

    @property
    def is_progressive(self) -> bool:
        """True when a single format carries both audio and video."""
        return self.has_video and self.has_audio

    @property
    def quality(self) -> tuple[int, int, int]:
        return (
            self.height or 0,
            int(self.tbr or 0),
            int(self.filesize or 0),
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Format":
        """Rebuild a Format from ``to_dict()`` output (unknown keys ignored)."""
        known = {item.name for item in fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in known})

    def label(self) -> str:
        resolution = f"{self.width}x{self.height}" if self.width and self.height else (f"{self.height}p" if self.height else "-")
        codecs = f"{self.vcodec or '?'}+{self.acodec or '?'}"
        bitrate = f"{self.tbr}k" if self.tbr else "-"
        return f"{self.format_id:<10} {self.ext:<6} {resolution:<12} {bitrate:<9} {codecs:<24} {self.format_note or ''}".rstrip()


@dataclass
class MediaInfo:
    id: str
    title: str
    webpage_url: str
    formats: list[Format] = field(default_factory=list)
    extractor: str | None = None
    thumbnail: str | None = None
    description: str | None = None
    duration: int | None = None
    uploader: str | None = None
    timestamp: int | None = None
    is_live: bool = False
    availability: str = "public"
    subtitles: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    playlist_id: str | None = None
    autonumber: int | None = None
    chapters: list[dict[str, Any]] = field(default_factory=list)
    embed_urls: list[str] = field(default_factory=list)

    def get_format(self, format_id: str) -> Format | None:
        return next((f for f in self.formats if f.format_id == format_id), None)

    def sorted_formats(self, audio_only: bool = False, video_only: bool = False) -> list[Format]:
        items = self.formats
        if audio_only:
            items = [f for f in items if f.is_audio_only or (f.vcodec == "none")]
        elif video_only:
            items = [f for f in items if f.is_video_only]
        return sorted(items, key=lambda f: f.quality)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "webpage_url": self.webpage_url,
            "extractor": self.extractor,
            "thumbnail": self.thumbnail,
            "description": self.description,
            "duration": self.duration,
            "uploader": self.uploader,
            "timestamp": self.timestamp,
            "is_live": self.is_live,
            "availability": self.availability,
            "subtitles": deepcopy(self.subtitles),
            "playlist_id": self.playlist_id,
            "autonumber": self.autonumber,
            "chapters": deepcopy(self.chapters),
            "embed_urls": list(self.embed_urls),
            "formats": [asdict(f) for f in self.formats],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MediaInfo":
        """Rebuild a MediaInfo from ``to_dict()`` output (round-trip JSON)."""
        known = {item.name for item in fields(cls)}
        payload = {key: value for key, value in data.items() if key in known}
        payload["formats"] = [
            fmt if isinstance(fmt, Format) else Format.from_dict(fmt)
            for fmt in payload.get("formats", [])
        ]
        return cls(**payload)
