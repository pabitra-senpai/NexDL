"""Download community declarative rules into the user rules directory."""

from __future__ import annotations

import json
import os
import urllib.parse
from pathlib import Path
from typing import Any

from .exceptions import NexDLError
from .networking import HttpClient

DEFAULT_RULES_URL = (
    "https://raw.githubusercontent.com/pabitra-senpai/nexdl-rules/main/"
)


def user_rules_dir() -> Path:
    return Path(os.path.expanduser("~/.config/nexdl/rules"))


def update_rules(
    url: str = DEFAULT_RULES_URL,
    http: HttpClient | None = None,
    logger: Any = None,
) -> list[str]:
    """Fetch an index.json + rule files and write them to the user rules dir."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise NexDLError("Community rules URL must use HTTPS")
    http = http or HttpClient()
    base = url if url.endswith("/") else url + "/"
    try:
        index = http.get_json(base + "index.json")
    except Exception as exc:
        raise NexDLError(f"Could not fetch rules index: {exc}") from exc
    names = index.get("rules") if isinstance(index, dict) else None
    if not isinstance(names, list) or not names:
        raise NexDLError("Rules index has no 'rules' list")

    directory = user_rules_dir()
    directory.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name in names:
        if not isinstance(name, str):
            continue
        safe = Path(name).name
        if safe != name or not safe.endswith(".json") or safe.startswith("_"):
            continue  # no traversal, no templates
        try:
            rule = http.get_json(base + safe)
        except Exception as exc:
            if logger:
                logger(f"skip {safe}: {exc}")
            continue
        if not isinstance(rule, dict) or not rule.get("name") or not rule.get("url_pattern"):
            if logger:
                logger(f"skip {safe}: invalid rule")
            continue
        target = directory / safe
        target.write_text(
            json.dumps(rule, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        written.append(str(target))
    return written
