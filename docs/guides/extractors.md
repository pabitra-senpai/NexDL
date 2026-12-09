# Adding an extractor

## Python extractor

Subclass `InfoExtractor`, implement `_extract`, and register it in
`nexdl/extractors/__init__.py` **before** `GenericIE`:

```python
from nexdl.extractors.common import InfoExtractor

class ExampleIE(InfoExtractor):
    IE_NAME = "example"
    _VALID_URL = r"https?://example\.com/watch\?v=(?P<id>\d+)"

    def _extract(self, match, url, **opts):
        video_id = match.group("id")
        data = self._json(f"https://api.example.com/video/{video_id}")
        fmt = self._format(data["url"], format_id="0", ext="mp4")
        return self._build_info(match, url, video_id, data["title"], [fmt])
```

Add an offline test under `tests/` using `tests.fakes.FakeHttpClient`.

## Declarative JSON rule

Simple sites need no Python. Copy `nexdl/extractors/rules/_template.json` to
`my-site.json` (no leading underscore), then set `name`, `url_pattern`,
`endpoints` and dotted JSON paths for fields and formats:

```json
{
  "name": "my-site",
  "url_pattern": "(?ix)^https?://(?:www\\.)?my-site\\.com/watch\\?v=(?P<id>[\\w-]+)",
  "endpoints": [{"method": "GET", "url": "https://api.my-site.com/video/{id}"}],
  "fields": {"title": "data.title", "duration": "data.duration"},
  "formats": [{
    "source": "data.formats.*",
    "url": ["url", "src"],
    "format_id": "id",
    "height": "height"
  }]
}
```

Files starting with `_` are ignored by `load_rules()`. Broken rules are
reported in `nexdl.declarative.RULE_LOAD_ERRORS`.

## Entry-point plugin

Ship your extractor as a separate package — no fork required:

```toml
# your-plugin/pyproject.toml
[project.entry-points."nexdl.extractors"]
my_site = "my_package.extractor:MySiteIE"
```

Plugins are registered before `GenericIE`. Install the plugin package before
importing `nexdl`, since the registry is assembled at import time.
