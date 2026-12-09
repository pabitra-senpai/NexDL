"""Declarative extractor rules.

A rule is a small JSON document describing *where* metadata lives in a site's
public API response. One generic engine turns rules into real ``InfoExtractor``
subclasses, so adding a simple site needs data, not new Python code.

Rule files live in ``nexdl/extractors/rules/*.json`` and ship with the package.
"""

from __future__ import annotations

import html
import json
import re
import urllib.parse
from importlib import resources
from typing import Any
from collections.abc import Iterator

from .exceptions import ExtractorError
from .extractors.common import InfoExtractor
from .models import Format, MediaInfo
from .utils import (
    int_or_none,
    parse_duration,
    str_or_none,
    url_or_none,
)

RULE_LOAD_ERRORS: list[str] = []

_PACKAGE = "nexdl.extractors"
_RULES_DIR = "rules"


def _as_list(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def get_values(data: Any, dotted: str) -> list[Any]:
    """Resolve a dotted path; ``*`` expands every item of a list."""
    current: list[Any] = [data]
    for part in dotted.split("."):
        following: list[Any] = []
        for item in current:
            if part == "*":
                if isinstance(item, list):
                    following.extend(item)
            elif isinstance(item, dict) and part in item:
                following.append(item[part])
        current = following
        if not current:
            break
    return current


def first_value(data: Any, paths: Any) -> Any:
    for path in _as_list(paths):
        for value in get_values(data, path):
            if value not in (None, "", {}, []):
                return value
    return None


def _media_url(value: Any, base: str = "") -> str | None:
    text = html.unescape(str_or_none(value) or "").replace("\\/", "/")
    if not text:
        return None
    return url_or_none(urllib.parse.urljoin(base, text)) or url_or_none(text)


def _format_from_rule(
    extractor: InfoExtractor,
    entry: dict[str, Any],
    mapping: dict[str, Any],
    base_url: str,
) -> Format | None:
    url = _media_url(first_value(entry, mapping.get("url", "url")), base_url)
    if not url:
        return None
    kwargs: dict[str, Any] = {}
    for key, paths in mapping.items():
        if key == "url":
            continue
        value = first_value(entry, paths)
        if value is None:
            continue
        if key in {"width", "height", "tbr", "filesize", "fps"}:
            value = int_or_none(value) if key != "fps" else value
        kwargs[key] = value
    kwargs.setdefault("format_id", "0")
    kwargs.setdefault("ext", "mp4")
    return extractor._format(url, **kwargs)


def extract_from_rule(
    extractor: InfoExtractor,
    rule: dict[str, Any],
    match: Any,
    url: str,
    **opts: Any,
) -> MediaInfo:
    """Run one rule: fetch its endpoints and map values into ``MediaInfo``."""
    group_names = getattr(getattr(match, "re", None), "groupindex", {}) or {}
    context = {"url": url, "id": match.group("id") if "id" in group_names else ""}
    data: Any = {}
    for endpoint in rule.get("endpoints") or []:
        endpoint_url = str(endpoint.get("url", ""))
        try:
            endpoint_url = endpoint_url.format(**context)
        except (KeyError, IndexError):
            pass
        try:
            if endpoint.get("method", "GET").upper() == "POST":
                data = extractor._post_json(
                    endpoint_url, endpoint.get("body") or {},
                    headers=endpoint.get("headers") or {},
                )
            else:
                data = extractor._json(endpoint_url, headers=endpoint.get("headers") or {})
        except ExtractorError:
            continue
        if data:
            break

    formats: list[Format] = []
    for mapping in rule.get("formats") or []:
        source = mapping.get("source", "")
        for entry in get_values(data, source):
            if not isinstance(entry, dict):
                continue
            fmt = _format_from_rule(extractor, entry, mapping, url)
            if fmt is not None:
                formats.append(fmt)

    subtitles: dict[str, list[dict[str, Any]]] = {}
    sub_rule = rule.get("subtitles")
    if sub_rule:
        for entry in get_values(data, sub_rule.get("source", "")):
            if not isinstance(entry, dict):
                continue
            track_url = _media_url(first_value(entry, sub_rule.get("url", "url")), url)
            lang = str_or_none(first_value(entry, sub_rule.get("lang", "language"))) or "und"
            if track_url:
                subtitles.setdefault(lang, []).append(
                    {
                        "url": track_url,
                        "ext": str_or_none(first_value(entry, sub_rule.get("ext", "vtt"))) or "vtt",
                        "name": str_or_none(first_value(entry, sub_rule.get("name", "label"))) or lang,
                    }
                )

    if not formats:
        raise ExtractorError(f"Rule {rule.get('name')} found no formats")

    fields = rule.get("fields") or {}
    title_value = first_value(data, fields.get("title", "title"))
    duration_value = first_value(data, fields.get("duration", "duration"))
    duration = parse_duration(duration_value)
    if duration is None:
        duration = int_or_none(duration_value)
    thumb = _media_url(first_value(data, fields.get("thumbnail", "thumbnail")), url)
    video_id = str(context["id"] or first_value(data, fields.get("id", "id")) or "video")

    return extractor._build_info(
        match,
        url,
        video_id,
        str_or_none(title_value) or f"{rule.get('name', 'rule')} {video_id}",
        formats,
        webpage_url=url,
        thumbnail=thumb,
        description=str_or_none(first_value(data, fields.get("description", "description"))),
        duration=duration,
        uploader=str_or_none(first_value(data, fields.get("uploader", "uploader"))),
        subtitles=subtitles,
    )


def make_extractor(rule: dict[str, Any]) -> type[InfoExtractor]:
    """Build an ``InfoExtractor`` subclass from one rule."""
    rule = dict(rule)

    class _RuleIE(InfoExtractor):
        IE_NAME = str(rule.get("name") or "rule")
        IE_DESC = str(rule.get("description") or IE_NAME)
        _VALID_URL = str(rule.get("url_pattern") or "")

        def _extract(self, match: Any, url: str, **opts: Any) -> MediaInfo:
            return extract_from_rule(self, rule, match, url, **opts)

    _RuleIE.__name__ = f"{_RuleIE.IE_NAME}IE".replace("-", "_")
    return _RuleIE


def load_rules() -> Iterator[dict[str, Any]]:
    """Yield validated rules from the package and the user rules directory."""
    RULE_LOAD_ERRORS.clear()
    sources: list[Any] = []
    try:
        sources.append(resources.files(_PACKAGE).joinpath(_RULES_DIR))
    except (FileNotFoundError, ModuleNotFoundError, TypeError):
        pass
    try:
        from .rules_update import user_rules_dir

        directory = user_rules_dir()
        if directory.is_dir():
            sources.append(directory)
    except Exception:
        pass
    paths: list[Any] = []
    for source in sources:
        try:
            paths.extend(sorted(source.iterdir(), key=lambda item: item.name))
        except Exception:
            continue
    seen: set[str] = set()
    for path in paths:
        if path.name.startswith("_") or not path.name.endswith(".json"):
            continue
        try:
            rule = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            RULE_LOAD_ERRORS.append(f"{path.name}: {exc}")
            continue
        if not isinstance(rule, dict):
            RULE_LOAD_ERRORS.append(f"{path.name}: not an object")
            continue
        name = str(rule.get("name") or "")
        pattern = str(rule.get("url_pattern") or "")
        if not name or not pattern or name in seen:
            RULE_LOAD_ERRORS.append(f"{path.name}: invalid or duplicate rule")
            continue
        try:
            re.compile(pattern, re.I)
        except re.error as exc:
            RULE_LOAD_ERRORS.append(f"{path.name}: bad url_pattern ({exc})")
            continue
        seen.add(name)
        yield rule
