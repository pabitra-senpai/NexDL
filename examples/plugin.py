"""External extractor registered via the ``nexdl.extractors`` entry-point group.

Install this package with:

    [project.entry-points."nexdl.extractors"]
    example = "plugin:ExampleIE"
"""

from __future__ import annotations

import re
from typing import Any

from nexdl import extract_info
from nexdl.extractors.common import InfoExtractor
from nexdl.models import MediaInfo


class ExampleIE(InfoExtractor):
    IE_NAME = "example"
    _VALID_URL = r"https?://example\.com/watch\?v=(?P<id>\d+)"

    def _extract(self, match: re.Match[str], url: str, **opts: Any) -> MediaInfo:
        video_id = match.group("id")
        data = self._json(f"https://example.com/api/{video_id}")
        fmt = self._format(data["url"], format_id="0", ext="mp4")
        return self._build_info(match, url, video_id, data["title"], [fmt])


if __name__ == "__main__":
    info = extract_info("https://example.com/watch?v=1")
    print(info.title)
