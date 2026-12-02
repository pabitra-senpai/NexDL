# Architecture

NexDL mirrors the *shape* of yt-dlp without copying its code. Every layer is
replaceable and has no third-party Python dependencies.

```
nexdl/
  networking.py    HttpClient / Response / StreamResponse (urllib + gzip + retries)
  utils.py         URL, MIME, ISO-duration, filename, MPD/HLS manifest helpers
  models.py        Format, MediaInfo dataclasses
  exceptions.py    NexDLError hierarchy
  extractors/
    common.py      InfoExtractor base (routing, HTML/JSON helpers)
    youtube.py     InnerTube player API, pluggable PoToken, cipher detection
    tiktok.py      item-detail API + __UNIVERSAL_DATA_FOR_REHYDRATION__ fallback
    instagram.py   JSON-LD + public media info API
    facebook.py    og: video, data-video-url, DASH MPD parsing
    dailymotion.py player metadata API
    vimeo.py       player config API
    reddit.py      public .json endpoint
    twitter.py     syndication API + fallback
    bluesky.py     AT Protocol XRPC
    generic.py     JSON-LD / meta / HTML media / regex fallback
  downloader.py    format selector, resumable HTTP, HLS/DASH segments + ffmpeg merge
  cli.py           command line front end
```

## Flow

1. `extract_info(url, http=None, **opts)` asks `get_extractor()` for the first
   extractor whose `_VALID_URL` regex matches. `GenericIE` is deliberately last.
2. The extractor fetches public metadata, builds `Format` entries and returns
   one `MediaInfo`. Extractors never touch the filesystem.
3. `Downloader.download()` resolves a selector such as `best[height<=720]`,
   `audio`, `22+140`, downloads each selected format and optionally merges with
   `ffmpeg -c copy`.
4. Progress callbacks receive `(downloaded, total, bytes_per_second)` so a
   Flutter/Kotlin host can drive its own UI.

## Adding an extractor

```python
from nexdl.extractors.common import InfoExtractor

class ExampleIE(InfoExtractor):
    IE_NAME = "example"
    _VALID_URL = r"https?://example\.com/watch\?v=(?P<id>\d+)"

    def _extract(self, match, url, **opts):
        video_id = match.group("id")
        data = self._json(f"https://example.com/api/{video_id}")
        fmt = self._format(data["url"], format_id="0", ext="mp4")
        return self._build_info(match, url, video_id, data["title"], [fmt])
```

Register it in `nexdl/extractors/__init__.py` (before `GenericIE`) and add a
test under `tests/`.

## Design decisions

- **Stdlib only** — runs inside Termux/Android and desktop Python alike.
- **No bundled tokens/keys** — YouTube's API key is read from the watch page at
  runtime, with a widely published fallback key. PoToken/visitor data are
  caller-supplied (`opts["po_token"]`, `opts["visitor_data"]`).
- **Ciphered YouTube formats are resolved by a caller-supplied solver**, never
  silently faked. `opts["format_decipher"]` may be `callback(entry) -> url`
  (a dict with a `url` key also works); legacy `callback(url, cipher)` callers
  are supported. Without a working callback, `FormatError` is raised.
- **Format models are plain dataclasses** — trivially serialisable for a
  platform channel / REST bridge.
- **Resumable downloads** — `.part` files plus HTTP Range where supported.
- **HLS/DASH segmentation** — `utils.py` resolves segment URLs, init segments
  and byte ranges; `downloader.py` fetches them with our headers and uses
  ffmpeg only when separate audio/video streams must be merged.
