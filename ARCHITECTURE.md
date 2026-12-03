# Architecture

NexDL mirrors the *shape* of yt-dlp without copying its code. Every layer is
replaceable and has no third-party Python dependencies.

```
nexdl/
  networking.py    HttpClient / Response / StreamResponse (urllib + gzip/deflate + retries, cookies, proxies, request delay)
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
  playlist.py      YouTube playlist/channel discovery (flat entries)
  declarative.py   JSON rules -> InfoExtractor subclasses (dotted JSON paths)
  extractors/rules/  *.json rule files (underscore-prefixed files ignored)
  downloader.py    format selector (with fallback), resumable HTTP, bounded-parallel HLS/DASH segments, decrypt callback, ffmpeg merge, subtitles, sidecars, post-processing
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
5. With `subtitles=True`, `Downloader._save_subtitles()` writes the tracks from
   `MediaInfo.subtitles` next to the media file as `.<lang>.<format>`; the list
   actually written is exposed as `Downloader.last_subtitles`.
6. For YouTube playlists/channels, `playlist.py` resolves flat entries first,
   then each entry goes through the same `extract_info()` path above.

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
test under `tests/`. External packages can do the same without patching NexDL
by advertising their class under the `nexdl.extractors` entry-point group;
`_load_external_extractors()` loads them at import time and inserts them before
`GenericIE`.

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
- **Entry-point plugins** — third-party extractors register via
  `nexdl.extractors`; the registry is assembled at import time and
  `GenericIE` always stays last.
- **Playable `best`** — when no muxed format matches, `best`/`worst` return a
  video + audio pair so the downloader merges it instead of saving a silent video.
- **Subtitles** — YouTube caption tracks are exposed in `MediaInfo.subtitles`
  (JSON-friendly) and written only on request.
- **Resilient segments** — HLS/DASH segment requests retry with a small
  backoff; parallel fetches keep at most `2 * max_workers` segments in memory
  while preserving playlist order.
- **Encrypted HLS** — a caller-supplied `decrypt_segment(data, key_attrs)`
  callback handles AES-128 keys; no key material or crypto dependency is shipped.
- **Playlists stay flat** — `playlist.py` only discovers entries; each entry is
  still extracted by the normal single-video path, so no model changes are needed.
- **Typed library** — `nexdl/py.typed` makes the inline annotations visible to
  downstream type checkers (PEP 561).
- **Host allowlist** — `opts["allowed_hosts"]` is checked centrally in
  `extract_info()` so the generic fallback cannot open arbitrary hosts.
- **Parallel isolation** — each batch worker builds its own `HttpClient` and
  cookie jar; progress output is suppressed to avoid interleaved lines.
- **Failure containment** — unexpected extractor exceptions become
  `ExtractorError`; broken plugins are recorded in `EXTRACTOR_LOAD_ERRORS`;
  redirects are re-checked against `allowed_hosts`.
- **Integrity** — optional `Format.sha256` is verified before a `.part` file is
  promoted; archive files use a cross-process lock where available.
- **Declarative scaling** — simple sites are JSON rules resolved by one engine;
  dedicated Python extractors remain for complex sites and are registered first.
- **Post-processing** — optional ffmpeg passes write metadata/chapters, attach
  a thumbnail or remux; sidecars (`.info.json`, `.description`, thumbnail) are
  written next to the media and reported via `Downloader.last_sidecars`.
- **Chapters** — parsed from ``00:00 Title`` description lines for every site,
  exposed in `MediaInfo.chapters` and written as ffmetadata when requested.
