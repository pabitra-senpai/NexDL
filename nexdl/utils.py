"""Small, dependency-free helpers shared by extractors and the downloader."""

from __future__ import annotations

import html
import os
import re
import urllib.parse
from datetime import datetime, timezone
from typing import Any, Iterable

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


def _iter_tags(xml_text: str, tag: str) -> Iterable[dict[str, Any]]:
    """Tiny namespace-agnostic XML tag iterator (enough for MPD manifests)."""
    import xml.etree.ElementTree as ET

    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    result = []
    for elem in root.iter():
        local = elem.tag.rsplit("}", 1)[-1].lower()
        if local != tag.lower():
            continue
        attrs = {k.rsplit("}", 1)[-1]: v for k, v in elem.attrib.items()}
        text = (elem.text or "").strip()
        result.append({"attrs": attrs, "text": text, "elem": elem})
    return result


def parse_mpd(manifest: str, base_url: str = "") -> list[dict[str, Any]]:
    """Parse a DASH MPD into format dictionaries (BaseURL only, no segments)."""
    formats: list[dict[str, Any]] = []
    for rep in _iter_tags(manifest, "Representation"):
        attrs = rep["attrs"]
        base = rep["elem"].find(".//{*}BaseURL")
        url = (base.text or "").strip() if base is not None else rep["text"]
        if not url:
            continue
        url = urllib.parse.urljoin(base_url, html.unescape(url))
        mime = attrs.get("mimeType", attrs.get("mime", ""))
        ext, codecs = codecs_from_mime(mime)
        formats.append(
            {
                "url": url,
                "format_id": attrs.get("id") or str(len(formats)),
                "ext": ext,
                "protocol": "https",
                "width": int_or_none(attrs.get("width")),
                "height": int_or_none(attrs.get("height")),
                "fps": float_or_none(attrs.get("frameRate")),
                "tbr": int_or_none(attrs.get("bandwidth"), scale=0.001),
                "vcodec": "none" if mime.startswith("audio/") else (codecs.split(",")[0] if codecs else None),
                "acodec": "none" if mime.startswith("video/") else (codecs.split(",")[-1] if codecs else None),
                "format_note": attrs.get("FBQualityLabel") or attrs.get("qualityLabel") or mime,
                "http_headers": {},
            }
        )
    return formats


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
            for part in line[len("#EXT-X-STREAM-INF:") :].split(","):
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
                    "format_id": current.get("name") or str(len(formats)),
                    "ext": "m3u8",
                    "protocol": "hls",
                    "width": int_or_none(current.get("resolution", "").split("x")[0]) if "resolution" in current else None,
                    "height": height or (int_or_none(current.get("resolution", "").split("x")[-1]) if "resolution" in current else None),
                    "tbr": int_or_none(current.get("bandwidth"), scale=0.001),
                    "format_note": "HLS" + (f" {height}p" if height else ""),
                    "http_headers": {},
                }
            )
            current = {}
    return formats


def format_bytes(num: int | None) -> str:
    if num is None:
        return "N/A"
    value = float(num)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(value) < 1024:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} PiB"


def format_template(template: str, info: Any, ext: str) -> str:
    """Expand the small subset of yt-dlp-style output template fields."""
    values = {
        "id": getattr(info, "id", "unknown"),
        "title": sanitize_filename(getattr(info, "title", "video") or "video"),
        "uploader": sanitize_filename(getattr(info, "uploader", "") or "unknown"),
        "ext": ext,
        "extractor": getattr(info, "extractor", "") or "generic",
    }
    result = template
    for key, value in values.items():
        result = result.replace(f"%({key})s", str(value))
    directory = os.path.dirname(result)
    basename = sanitize_filename(os.path.basename(result), max_len=200)
    if directory:
        os.makedirs(directory, exist_ok=True)
        return os.path.join(directory, basename)
    return basename
