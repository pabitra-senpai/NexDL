"""Small, dependency-free helpers shared by extractors and the downloader."""

from __future__ import annotations

import html
import math
import os
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Any

_URL_RE = re.compile(r"^https?://", re.I)
_ILLEGAL_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def url_or_none(value: Any) -> str | None:
    if isinstance(value, str) and _URL_RE.match(value.strip()):
        return value.strip()
    return None


def int_or_none(value: Any, scale: float = 1) -> int | None:
    try:
        if isinstance(value, bool):
            return None
        return int(float(value) * scale)
    except (TypeError, ValueError):
        return None


def float_or_none(value: Any) -> float | None:
    try:
        if isinstance(value, bool):
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_duration(value: Any) -> int | None:
    """Parse ISO-8601 (PT1H2M3S), HH:MM:SS or a plain number of seconds."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    text = str(value).strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return int(float(text))
    iso = re.fullmatch(
        r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", text, re.I
    )
    if iso and any(iso.groups()):
        days, hours, minutes, seconds = iso.groups()
        return int(
            int(days or 0) * 86400
            + int(hours or 0) * 3600
            + int(minutes or 0) * 60
            + float(seconds or 0)
        )
    parts = [p for p in text.split(":") if p != ""]
    if 2 <= len(parts) <= 3:
        try:
            nums = [float(p) for p in parts]
            return int(sum(n * 60 ** (len(nums) - i - 1) for i, n in enumerate(nums)))
        except ValueError:
            return None
    return None


def parse_chapters(description: str | None) -> list[dict[str, Any]]:
    """Parse ``00:00 Intro`` / ``1:02:03 Topic`` lines from a description."""
    if not description:
        return []
    found: list[dict[str, Any]] = []
    for line in description.splitlines():
        match = re.match(r"^\s*(\d{1,2}:\d{2}(?::\d{2})?)\s*[^\w]*\s*(.+?)\s*$", line)
        if not match:
            continue
        start = parse_duration(match.group(1))
        if start is None:
            continue
        found.append({"start_time": start, "end_time": None, "title": match.group(2)})
    for index, chapter in enumerate(found[:-1]):
        chapter["end_time"] = found[index + 1]["start_time"]
    return found


def sanitize_filename(name: str, max_len: int = 120) -> str:
    """Cross-platform filename sanitation (no path separators, no control chars)."""
    name = html.unescape(name or "").strip()
    name = _ILLEGAL_FILENAME.sub("_", name)
    name = re.sub(r"\s+", " ", name)
    name = name.strip(" .")
    if not name:
        name = "nexdl"
    if len(name) > max_len:
        name = name[:max_len].rstrip(" .")
    return name


def determine_ext(url: str, default: str = "mp4") -> str:
    path = urllib.parse.urlsplit(url or "").path
    match = re.search(r"\.([A-Za-z0-9]{2,5})$", path)
    if match:
        ext = match.group(1).lower()
        if ext in {"m3u8", "mpd", "mp4", "m4a", "webm", "mkv", "mp3", "aac", "jpg", "jpeg", "png", "webp", "gif", "flv", "ts"}:
            return ext
    return default


def codecs_from_mime(mime: str | None) -> tuple[str, str]:
    """Return (container_ext, codec_string) from a mime type string."""
    original = mime or ""
    mime = original.split(";", 1)[0].strip().lower()
    container = {
        "video/mp4": "mp4",
        "audio/mp4": "m4a",
        "video/webm": "webm",
        "audio/webm": "webm",
        "video/quicktime": "mov",
        "audio/mpeg": "mp3",
        "application/x-mpegurl": "m3u8",
        "application/vnd.apple.mpegurl": "m3u8",
        "application/dash+xml": "mpd",
    }.get(mime, "mp4")
    codec_match = re.search(r'codecs\s*=\s*"([^"]+)"', original, re.I)
    codecs = codec_match.group(1) if codec_match else ""
    return container, codecs


def search_regex(
    pattern: str | re.Pattern[str],
    text: str,
    name: str = "value",
    default: Any = None,
    group: int | str = 1,
    flags: int = re.DOTALL,
) -> Any:
    if isinstance(pattern, str):
        pattern = re.compile(pattern, flags)
    match = pattern.search(text or "")
    if not match:
        return default
    try:
        return match.group(group)
    except (IndexError, KeyError):
        return default


def parse_iso_timestamp(value: Any) -> int | None:
    """Parse an ISO-8601 date/datetime into a Unix timestamp."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return int(parsed.timestamp())
    except (TypeError, ValueError):
        return None


def parse_json_ld(html_text: str) -> list[dict[str, Any]]:
    """Extract every JSON-LD object from a page, flattening @graph entries."""
    import json

    out: list[dict[str, Any]] = []
    for raw in re.findall(
        r'<script[^>]+type\s*=\s*["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text or "",
        re.I | re.DOTALL,
    ):
        raw = html.unescape(raw).strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue
        candidates = data if isinstance(data, list) else [data]
        for candidate in candidates:
            if not isinstance(candidate, dict):
                continue
            out.append(candidate)
            graph = candidate.get("@graph")
            if isinstance(graph, list):
                out.extend(g for g in graph if isinstance(g, dict))
    return out


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _mpd_parents(root: Any) -> dict[Any, Any]:
    return {child: parent for parent in root.iter() for child in parent}


def _mpd_inherited(elem: Any, parents: dict[Any, Any], name: str) -> Any | None:
    """Find a child element on ``elem`` or any ancestor (Period/AdaptationSet)."""
    node: Any | None = elem
    while node is not None:
        for child in node:
            if _local_name(child.tag) == name.lower():
                return child
        node = parents.get(node)
    return None


def _mpd_substitute(template: str, rep_id: str, bandwidth: int | None, number: int, time: int) -> str:
    return (
        template.replace("$RepresentationID$", rep_id)
        .replace("$Bandwidth$", str(bandwidth or 0))
        .replace("$Number$", str(number))
        .replace("$Time$", str(time))
    )


def _mpd_segments(
    elem: Any,
    parents: dict[Any, Any],
    attrs: dict[str, str],
    base_url: str,
    duration_ms: int,
) -> tuple[list[str], str | None]:
    """Resolve segment URLs from SegmentTemplate/SegmentList (or none)."""
    rep_id = attrs.get("id") or ""
    bandwidth = int_or_none(attrs.get("bandwidth"))

    def resolve(template: str) -> str:
        return urllib.parse.urljoin(base_url, html.unescape(template))

    template = _mpd_inherited(elem, parents, "SegmentTemplate")
    if template is not None:
        tattrs = {_local_name(k): v for k, v in template.attrib.items()}
        media = tattrs.get("media")
        if not media:
            return [], None
        timescale = int_or_none(tattrs.get("timescale")) or 1
        start_number = int_or_none(tattrs.get("startNumber")) or 1
        init = tattrs.get("initialization")
        init_url = resolve(_mpd_substitute(init, rep_id, bandwidth, 0, 0)) if init else None
        urls: list[str] = []
        timeline = None
        for child in template:
            if _local_name(child.tag) == "segmenttimeline":
                timeline = child
                break
        if timeline is not None:
            time = 0
            number = start_number
            for entry in timeline:
                if _local_name(entry.tag) != "s":
                    continue
                sattrs = {_local_name(k): v for k, v in entry.attrib.items()}
                if sattrs.get("t") is not None:
                    time = int_or_none(sattrs["t"]) or 0
                seg_duration = int_or_none(sattrs.get("d")) or 0
                repeat = int_or_none(sattrs.get("r")) or 0
                for _ in range(repeat + 1):
                    urls.append(resolve(_mpd_substitute(media, rep_id, bandwidth, number, time)))
                    number += 1
                    time += seg_duration
        else:
            seg_duration = int_or_none(tattrs.get("duration")) or 0
            if not seg_duration:
                return [], init_url
            if not duration_ms:
                return [], init_url
            total_ticks = duration_ms * timescale / 1000
            count = max(1, math.ceil(total_ticks / seg_duration))
            for index in range(count):
                number = start_number + index
                urls.append(
                    resolve(
                        _mpd_substitute(
                            media, rep_id, bandwidth, number, index * seg_duration
                        )
                    )
                )
        return urls, init_url

    segment_list = _mpd_inherited(elem, parents, "SegmentList")
    if segment_list is not None:
        urls = []
        init_url = None
        for child in segment_list:
            local = _local_name(child.tag)
            if local == "initialization":
                source = child.attrib.get("sourceURL")
                if source:
                    init_url = resolve(source)
            elif local == "segmenturl":
                media = child.attrib.get("media")
                if media:
                    urls.append(resolve(media))
        return urls, init_url
    return [], None


def parse_mpd(manifest: str, base_url: str = "") -> list[dict[str, Any]]:
    """Parse a DASH MPD into format dictionaries (BaseURL/SegmentTemplate/SegmentList)."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(manifest)
    except ET.ParseError:
        return []
    parents = _mpd_parents(root)
    duration_seconds = parse_duration(root.attrib.get("mediaPresentationDuration")) or 0
    duration_ms = int(duration_seconds * 1000)
    formats: list[dict[str, Any]] = []
    for elem in root.iter():
        if _local_name(elem.tag) != "representation":
            continue
        attrs = {_local_name(key): value for key, value in elem.attrib.items()}
        base_el = elem.find(".//{*}BaseURL")
        if base_el is None:
            base_el = _mpd_inherited(elem, parents, "BaseURL")
        base_text = (base_el.text or "").strip() if base_el is not None else ""
        segment_base = urllib.parse.urljoin(base_url, html.unescape(base_text)) if base_text else base_url
        segment_urls, init_url = _mpd_segments(elem, parents, attrs, segment_base, duration_ms)
        direct_url = urllib.parse.urljoin(base_url, html.unescape(base_text)) if base_text else ""
        url = init_url or (
            segment_urls[0] if segment_urls else (direct_url or (elem.text or "").strip())
        )
        if not url:
            continue
        mime = attrs.get("mimeType", attrs.get("mime", ""))
        ext, codecs = codecs_from_mime(mime)
        formats.append(
            {
                "url": url,
                "format_id": attrs.get("id") or str(len(formats)),
                "ext": ext,
                "protocol": "dash" if segment_urls else "https",
                "width": int_or_none(attrs.get("width")),
                "height": int_or_none(attrs.get("height")),
                "fps": float_or_none(attrs.get("frameRate")),
                "tbr": int_or_none(attrs.get("bandwidth"), scale=0.001),
                "vcodec": "none" if mime.startswith("audio/") else (codecs.split(",")[0] if codecs else None),
                "acodec": "none" if mime.startswith("video/") else (codecs.split(",")[-1] if codecs else None),
                "format_note": attrs.get("FBQualityLabel") or attrs.get("qualityLabel") or mime,
                "http_headers": {},
                "segment_urls": segment_urls,
                "init_url": init_url,
            }
        )
    return formats


def is_hls_live(manifest: str) -> bool:
    """True when an HLS media playlist has no EXT-X-ENDLIST (live/event)."""
    return "#EXT-X-ENDLIST" not in (manifest or "")


def hls_target_duration(manifest: str) -> float | None:
    """Return EXT-X-TARGETDURATION in seconds, if present."""
    match = re.search(r"#EXT-X-TARGETDURATION:(\d+(?:\.\d+)?)", manifest or "")
    return float(match.group(1)) if match else None


def is_dash_live(manifest: str) -> bool:
    """True when a DASH MPD declares a dynamic (live) presentation."""
    match = re.search(r"<MPD\b[^>]*\btype\s*=\s*[\"']dynamic[\"']", manifest or "", re.I)
    return bool(match)


def _split_attrs(value: str) -> list[str]:
    """Split a comma-separated attribute list, ignoring commas inside quotes."""
    parts: list[str] = []
    current: list[str] = []
    quoted = False
    for char in value:
        if char == '"':
            quoted = not quoted
            current.append(char)
        elif char == "," and not quoted:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def parse_m3u8_master(manifest: str, base_url: str = "") -> list[dict[str, Any]]:
    """Parse an HLS master playlist into format dictionaries."""
    formats: list[dict[str, Any]] = []
    current: dict[str, Any] = {}
    for line in (manifest or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("#EXT-X-STREAM-INF:"):
            current = {}
            for part in _split_attrs(line[len("#EXT-X-STREAM-INF:") :]):
                if "=" in part:
                    key, value = part.split("=", 1)
                    current[key.strip().lower()] = value.strip()
        elif line.startswith("#") or not current:
            continue
        else:
            url = urllib.parse.urljoin(base_url, line)
            height = int_or_none(current.get("height"))
            formats.append(
                {
                    "url": url,
                    "format_id": (current.get("name") or str(len(formats))).strip('"'),
                    "ext": "m3u8",
                    "protocol": "hls",
                    "width": int_or_none(current.get("resolution", "").split("x")[0]) if "resolution" in current else None,
                    "height": height or (int_or_none(current.get("resolution", "").split("x")[-1]) if "resolution" in current else None),
                    "tbr": int_or_none(current.get("bandwidth"), scale=0.001),
                    "format_note": "HLS" + (f" {height}p" if height else ""),
                    "http_headers": {},
                    "audio_group": (current.get("audio") or "").strip('"'),
                }
            )
            current = {}
    return formats


def parse_m3u8_media(manifest: str, base_url: str = "") -> list[dict[str, Any]]:
    """Parse #EXT-X-MEDIA entries (alternate audio/subtitle renditions)."""
    out: list[dict[str, Any]] = []
    for line in (manifest or "").splitlines():
        line = line.strip()
        if not line.startswith("#EXT-X-MEDIA:"):
            continue
        attrs: dict[str, str] = {}
        for part in _split_attrs(line[len("#EXT-X-MEDIA:") :]):
            if "=" in part:
                key, value = part.split("=", 1)
                attrs[key.strip().lower()] = value.strip()
        uri = attrs.get("uri", "").strip('"')
        if not uri:
            continue
        out.append(
            {
                "type": attrs.get("type", "").upper(),
                "name": attrs.get("name", "").strip('"'),
                "group_id": attrs.get("group-id", "").strip('"'),
                "default": attrs.get("default", "").upper() == "YES",
                "url": urllib.parse.urljoin(base_url, html.unescape(uri)),
            }
        )
    return out


def format_bytes(num: int | None) -> str:
    if num is None:
        return "N/A"
    value = float(num)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(value) < 1024:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} PiB"


_UNIT_MULTIPLIERS = {
    "b": 1,
    "k": 1024,
    "m": 1024**2,
    "g": 1024**3,
    "t": 1024**4,
}


def parse_bytes(value: str) -> int | None:
    """Parse a human-readable byte size like ``50K``, ``1.5M`` or ``2G``."""
    if not value:
        return None
    text = value.strip()
    match = re.match(r"^(\d+(?:\.\d+)?)\s*([bkmgt]?)$", text, re.I)
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2).lower()
    return int(number * _UNIT_MULTIPLIERS[unit])


def format_template(
    template: str, info: Any, ext: str, autonumber: int | None = None
) -> str:
    """Expand the small subset of yt-dlp-style output template fields."""
    timestamp = getattr(info, "timestamp", None)
    try:
        upload_date = (
            datetime.fromtimestamp(int(timestamp), timezone.utc).strftime("%Y%m%d")
            if timestamp
            else "unknown"
        )
    except (TypeError, ValueError, OSError, OverflowError):
        upload_date = "unknown"
    values = {
        "id": getattr(info, "id", "unknown"),
        "title": sanitize_filename(getattr(info, "title", "video") or "video"),
        "uploader": sanitize_filename(getattr(info, "uploader", "") or "unknown"),
        "channel": sanitize_filename(getattr(info, "uploader", "") or "unknown"),
        "ext": ext,
        "extractor": getattr(info, "extractor", "") or "generic",
        "duration": int(getattr(info, "duration", None) or 0),
        "timestamp": int(timestamp or 0),
        "upload_date": upload_date,
        "playlist_id": getattr(info, "playlist_id", "") or "",
        "autonumber": int(autonumber or getattr(info, "autonumber", 0) or 0),
    }
    result = template
    for key, value in values.items():
        result = result.replace(f"%({key})s", str(value))
    directory = os.path.dirname(result)
    basename = sanitize_filename(os.path.basename(result), max_len=200)
    if directory:
        # Sanitize each directory component so template fields like
        # %(title)s in a path do not create illegal directory names.
        # Preserve absolute path indicator (leading empty component from split).
        parts = directory.split(os.sep)
        sanitized_parts = []
        for part in parts:
            if part == "":
                sanitized_parts.append("")
            else:
                sanitized_parts.append(sanitize_filename(part, max_len=200))
        directory = os.sep.join(sanitized_parts)
        os.makedirs(directory, exist_ok=True)
        return os.path.join(directory, basename)
    return basename
