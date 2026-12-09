<p align="center">
  <img src="assets/nexdl-logo.png" alt="NexDL" width="720">
</p>

<h1 align="center">NexDL</h1>

<p align="center">
  <strong>Clean-room, dependency-free Python library for extracting media metadata
  and downloading videos — built like yt-dlp, with one extractor per site.</strong>
</p>

<p align="center">
  <a href="nexdl/version.py"><img alt="version" src="https://img.shields.io/badge/version-0.3.0-blue.svg"></a>
  <a href="pyproject.toml"><img alt="python" src="https://img.shields.io/badge/python-%E2%89%A53.10-blue.svg"></a>
  <a href="LICENSE"><img alt="license" src="https://img.shields.io/badge/license-GPL--3.0--or--later-green.svg"></a>
  <a href="pyproject.toml"><img alt="runtime dependencies" src="https://img.shields.io/badge/runtime%20deps-0-brightgreen.svg"></a>
  <a href="https://github.com/pabitra-senpai/NexDL/actions/workflows/tests.yml"><img alt="tests" src="https://github.com/pabitra-senpai/NexDL/actions/workflows/tests.yml/badge.svg"></a>
  <a href="pyproject.toml"><img alt="platforms" src="https://img.shields.io/badge/platforms-Linux%20%7C%20Android%20%7C%20macOS%20%7C%20Windows-lightgrey.svg"></a>
</p>

> **Why NexDL?** Independent, minimal and easy to extend — one extractor per
> site, **zero third-party runtime dependencies**, and a clean dataclass-based
> API that any app can build on.

**Documentation:** https://pabitra-senpai.github.io/NexDL/

> One-time setup for the docs site: in **Settings → Pages**, set
> *Build and deployment → Source* to **Deploy from a branch**, choose
> **`gh-pages` / `(root)`**, and save. The `docs` workflow publishes to that
> branch on every push to `main`.

## What the badges mean

Most badges are **static and derived from this repository** — update them when
you cut a release. The `tests` badge is the only dynamic one: it comes from the
GitHub Actions workflow that runs the offline suite on every push and PR.

| Badge | Meaning | Source of truth |
|---|---|---|
| `version 0.2.0` | Current package version | [`nexdl/version.py`](nexdl/version.py) |
| `python ≥3.10` | Minimum supported Python (uses `X \| None` type syntax) | [`pyproject.toml`](pyproject.toml) |
| `license GPL-3.0-or-later` | Copyleft license; embedding in another project has obligations | [`LICENSE`](LICENSE) |
| `runtime deps 0` | Only the Python standard library is imported at runtime | [`pyproject.toml`](pyproject.toml) |
| `tests` (dynamic) | GitHub Actions runs the offline unit suite on push/PR across Python 3.10–3.13 | [workflow](.github/workflows/tests.yml) · [`tests/`](tests/) |
| `platforms …` | Stdlib-only code runs on desktop Python and Termux/Android | [`pyproject.toml`](pyproject.toml) |

## Highlights

- **One extractor per site** — 9 site extractors plus a universal generic fallback that scans JSON-LD, meta tags, `<video>`/`<audio>`/`<source>`/`<track>` elements, inline JSON, JavaScript variables, `data-*` attributes and raw media URLs — so a shared link from almost any site yields downloadable media URLs.
- **Embed discovery** — the generic extractor surfaces embedded player URLs (YouTube, Vimeo, Dailymotion, TikTok, ...) in `MediaInfo.embed_urls` for a second extraction pass.
- **Pluggable by design** — add an extractor by subclassing `InfoExtractor` and
  registering it before `GenericIE`.
- **Dataclass API** — `MediaInfo` and `Format` serialise straight to JSON for a
  Flutter/Kotlin/REST bridge.
- ** yt-dlp-like selectors** — `best`, `worst`, `audio`, `bestvideo+bestaudio`,
  `best[height<=720]`, `22+140`.
- **Resumable downloads** — `.part` files with HTTP Range where supported.
- **Subtitles when available** — YouTube caption tracks land in `MediaInfo.subtitles`; save them with `--write-subs` (VTT by default).
- **Plugin-friendly** — third-party extractors register through the `nexdl.extractors` entry-point group, no fork required.
- **Playlists** — YouTube playlists/channels resolve to flat entries with
  `--flat-playlist`, `--playlist-end` and `--download-archive`.
- **HLS & DASH in pure Python** — segment URLs, init segments and byte ranges
  are resolved locally; ffmpeg is used only for remuxing/merging. Encrypted HLS
  works through a caller-supplied decrypt callback — no keys are bundled.
- **Live stream recording** — `--live-duration N` polls live HLS/DASH manifests and records N seconds, appending new segments as they are published.
- **Browser cookie import** — `--cookies-from-browser firefox|chrome|chromium|brave|edge`
  reads local profiles with zero dependencies (Firefox SQLite + pure-Python
  AES-GCM for Chrome).
- **No bundled secrets** — no private API keys, signing secrets or token
  generators are shipped.

## Install

From PyPI:

```bash
pip install nexdl
```

From a checkout:

```bash
pip install -e .
# or
pip install .
```

Directly from the repository:

```bash
pip install git+https://github.com/pabitra-senpai/NexDL.git
```

Straight from source without installing:

```bash
python3 -m nexdl --help
```

### Host-app bridge (Flutter / Kotlin / REST)

NexDL ships a dependency-free JSON HTTP bridge so a mobile or desktop app can
drive downloads without embedding Python:

```bash
nexdl --serve --host 127.0.0.1 --port 8765
# optional: --token my-secret  (clients send Authorization: Bearer my-secret)
```

| Endpoint | Method | Purpose |
|---|---|---|
| `/health` | GET | `{"ok": true, "version": "..."}` |
| `/version` | GET | Package version |
| `/extract` | POST | `{"url": "...", "opts": {...}}` → `MediaInfo.to_dict()` |
| `/download` | POST | `{"url": "...", "format": "best", "output": "...", "opts": {}, "download_opts": {}}` → `{"job_id": "..."}` |
| `/status?id=<id>` | GET | Job state, progress, speed, final path |
| `/jobs` | GET | All jobs |
| `/cancel` | POST | `{"job_id": "..."}` → `{"ok": true}` |

Python-এও একই সার্ভার চালানো যায়:

```python
from nexdl import BridgeServer
server = BridgeServer(host="127.0.0.1", port=8765, token="my-secret").start()
# ... server.port, server.stop()
```

CORS enabled; the server binds to localhost by default. Downloads run in
background threads and progress is pollable via `/status`.

### Config file

NexDL reads an INI-style config file from `~/.config/nexdl/config.ini` (or the path
passed with `--config`). Options in the file are used as defaults; CLI flags always
take precedence.

Example `~/.config/nexdl/config.ini`:

```ini
[download]
format = best[height<=720]
output = Downloads/%(title)s-%(id)s.%(ext)s
limit-rate = 1M
sleep-requests = 0.5
quiet = false

[extract]
client = android
po-token = <your-po-token>
```

No third-party Python dependencies. `ffmpeg` is optional for progressive
downloads, but required when audio and video arrive as separate streams. HLS and
DASH manifests are downloaded segment by segment in pure Python — including HLS
alternate audio renditions and DASH `SegmentTemplate`/`SegmentList` manifests —
then remuxed with ffmpeg when needed. Encrypted playlists are rejected with
`DownloadError` instead of producing a broken file.

## Quick start

### CLI

```bash
# metadata / formats
nexdl --info "https://www.youtube.com/watch?v=..."
nexdl --list-formats "https://www.tiktok.com/@user/video/..."
nexdl --dump-json "https://vimeo.com/123456789"

# download the best playable (muxed) format
nexdl -f best -o "%(title)s-%(id)s.%(ext)s" "URL"

# best with height <= 720
nexdl -f "best[height<=720]" "URL"

# separate video + audio, then merge with ffmpeg
nexdl -f "bestvideo+bestaudio" "URL"

# one field, or a batch of URLs with 4 parallel segment workers
nexdl --print title "URL"
nexdl -a urls.txt --jobs 4 -o "downloads/%(title)s.%(ext)s"

# download with subtitles (all languages, or a filtered subset)
nexdl --write-subs "URL"
nexdl --write-subs --sub-langs en,bn --sub-format vtt "URL"

# playlists: list entries, or download with an archive of finished ids
nexdl --flat-playlist "https://www.youtube.com/playlist?list=..."
nexdl --download-archive done.txt --jobs 4 "https://www.youtube.com/@channel"
```

### Library

```python
from nexdl import Downloader, extract_info

info = extract_info("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
print(info.title, [(f.format_id, f.height) for f in info.formats])

Downloader().download(info, "clip.%(ext)s", format_spec="best[height<=720]")
```

`MediaInfo.to_dict()` includes `id`, `title`, `webpage_url`, `extractor`,
`thumbnail`, `description`, `duration`, `uploader`, `timestamp`, `is_live`,
`availability`, `subtitles` and `formats` — ready for a platform channel or REST
bridge. All `timestamp` values are Unix seconds.

## CLI reference

| Flag | Default | Purpose |
|---|---|---|
| `url` | — | Page/video URL or search URL (`ytsearch:query`, `ytsearch10:query`) |
| `-f`, `-F`, `--format` | `best` | Format selector |
| `-o`, `--output` | `%(title)s-%(id)s.%(ext)s` | Output template: `%(id)s`, `%(title)s`, `%(uploader)s`/`%(channel)s`, `%(ext)s`, `%(extractor)s`, `%(duration)s`, `%(timestamp)s`, `%(upload_date)s`, `%(playlist_id)s`, `%(autonumber)s` |
| `--list-formats` | off | Print formats and exit |
| `--dump-json` | off | Print `to_dict()` as JSON and exit |
| `--info` | off | Print a short summary and exit |
| `--print` | — | Print one field (`title`, `id`, `ext`, `extractor`, `url`, `duration`, `uploader`, `thumbnail`, `timestamp`, `webpage_url`) and exit |
| `-a`, `--batch-file` | — | Read URLs from a file (one per line, `#` comments allowed) |
| `--jobs` | `1` | Parallel HLS/DASH segment downloads |
| `--no-merge` | off | Do not merge separate audio/video |
| `--overwrite` | off | Replace existing output files |
| `--client` | `android` | YouTube client: `android`, `ios`, `web`, `tv` |
| `--po-token` | — | Caller-supplied PoToken |
| `--visitor-data` | — | Caller-supplied YouTube visitor data |
| `--write-info-json` | off | Save `to_dict()` as `<name>.info.json` |
| `--write-thumbnail` | off | Save the thumbnail next to the media |
| `--write-description` | off | Save the description as text |
| `--add-metadata` | off | Write title/artist and chapters with ffmpeg |
| `--embed-thumbnail` | off | Attach the thumbnail with ffmpeg |
| `--convert-format` | — | Remux to another extension (e.g. `mkv`) |
| `--write-subs` | off | Download available subtitle tracks |
| `--sub-langs` | — | Comma-separated language filter, e.g. `en,bn` (default: all) |
| `--sub-format` | `vtt` | Subtitle extension/format for saved files |
| `--list-extractors` | off | Print registered extractors and exit |
| `--flat-playlist` | off | List playlist entries instead of downloading |
| `--playlist-end` | — | Download at most N playlist entries |
| `--playlist-start` | `1` | First playlist entry to process |
| `--playlist-items` | — | Specific items to download (e.g. `1,3,5-7`) |
| `--playlist-reverse` | off | Reverse playlist order |
| `--download-archive` | — | Skip ids already listed in this file |
| `--no-playlist` | off | Ignore a playlist id in a watch URL |
| `--api-key` | — | Override the YouTube InnerTube API key |
| `--user-agent` | — | Override the HTTP User-Agent |
| `--referer` | — | Override the HTTP Referer |
| `--allow-hosts` | — | Comma-separated host allowlist (subdomains included) |
| `--proxy` | — | Proxy URL used for HTTP and HTTPS |
| `--cookies` | — | Netscape-format cookie file |
| `--cookies-from-browser` | — | Import cookies from `firefox`/`chrome`/`chromium`/`brave`/`edge` |
| `--browser-profile` | — | Profile name for `--cookies-from-browser` |
| `--add-headers` | — | Extra `KEY:VALUE` header (repeatable) |
| `--sleep-requests` | `0.0` | Seconds to wait before each HTTP request |
| `--limit-rate` | — | Max download speed (e.g. `50K`, `1M`, `2G`) |
| `--match-title` | — | Only download if title matches this regex |
| `--reject-title` | — | Skip download if title matches this regex |
| `--fragment-retries` | `2` | HLS/DASH segment retries |
| `--live-duration` | — | Record N seconds from a live HLS/DASH stream |
| `--live-poll` | `1.0` | Seconds between live playlist polls |
| `--extract-audio` | off | Extract audio only with ffmpeg |
| `--audio-format` | `mp3` | Audio format for `--extract-audio` |
| `--embed-subs` | off | Embed subtitles into the video with ffmpeg |
| `--split-chapters` | off | Split video into separate files by chapters |
| `--config` | — | Path to config file (default: `~/.config/nexdl/config.ini`) |
| `--serve` | off | Run a local JSON HTTP bridge for host apps |
| `--host` | `127.0.0.1` | Bridge bind host |
| `--port` | `8765` | Bridge bind port |
| `--token` | — | Optional Bearer token for the bridge |
| `--diagnostics` | off | Print retry/plugin diagnostics to stderr |
| `--timeout` | `20.0` | Network timeout in seconds |
| `--no-verify` | off | Disable TLS verification |
| `-q`, `--quiet` | off | Suppress progress output |
| `--version` | — | Print version and exit |

## Library options

Pass these as keyword arguments to `extract_info(url, **opts)`,
`Downloader.download(...)` or `HttpClient(...)`, as shown in the second column:

| Option | Used by | Purpose |
|---|---|---|
| `client` | YouTube | Client profile; one of `android`, `ios`, `web`, `tv` |
| `client_version` | YouTube | Override the client version string |
| `hl`, `gl` | YouTube | Language and region (`en`, `US`) |
| `params` | YouTube | Extra InnerTube `params` value |
| `po_token`, `visitor_data` | YouTube | Caller-supplied token material; never generated or bundled |
| `format_decipher` | YouTube | `callback(entry) -> URL`; also accepts legacy `callback(url, cipher)` |
| `allow_third_party_fallback` | Twitter/X | Opt in to `api.vxtwitter.com` when syndication fails (off by default) |
| `timeout` | all | Per-call network timeout when no custom `http` client is passed |
| `subtitles`, `sub_langs`, `sub_format` | Downloader | Write available subtitle tracks (default off, all languages, `vtt`) |
| `write_info_json`, `write_thumbnail`, `write_description` | Downloader | Save metadata sidecars; paths land in `Downloader.last_sidecars` |
| `add_metadata`, `embed_thumbnail`, `convert_format` | Downloader | Optional ffmpeg post-processing (needs ffmpeg) |
| `decrypt_segment` | Downloader | `callback(data, key_attrs) -> bytes` for AES-128 HLS; no keys are bundled |
| `cookiejar`, `proxies`, `sleep_requests`, `diagnostics` | HttpClient | Stdlib cookie jar, proxy map, request delay and a bounded diagnostics list for host apps |
| `extractor_retries` | all | Retry transient metadata failures with a small backoff (default 0) |
| `sha256` | Format | Optional integrity check for progressive downloads |
| `twitter_bearer` | Twitter/X | Caller-supplied bearer token used to activate a guest token |
| `api_key` | YouTube | Override the public InnerTube key when page scraping fails |
| `allowed_hosts` | `extract_info`, HttpClient | Restrict routing to these hosts, re-checked after redirects |
| `autonumber` | Downloader | Value for `%(autonumber)s` in the output template |
| `playlist_end` | `extract_playlist` | Limit the number of returned playlist entries |

YouTube formats whose URLs are signature-ciphered are resolved by your own
solver — NexDL ships no decrypter:

```python
info = extract_info(
    url,
    client="android",
    po_token="<generated by your own app>",
    visitor_data="<from your own WebView client>",
    format_decipher=lambda entry: "https://.../videoplayback?sig=...",
)
```

### Format selectors

| Selector | Result |
|---|---|
| `best` / `worst` | Highest / lowest **playable** format; muxed formats are preferred. If only separate streams match, video + audio are selected together and merged with ffmpeg |
| `audio`, `bestaudio` | Audio-only formats |
| `video`, `bestvideo` | Video-only formats (merge with `bestaudio`) |
| `best[height<=720]` | Filter by `height`, `width`, `tbr` or `fps` with `<=`, `>=`, `==`, `<`, `>` |
| `best[ext=mp4]` | Filter by `acodec`, `vcodec`, `ext`, `protocol`, `id`, `format_id` or `source` |
| `22`, `id=140` | Select by format id |
| `22+140`, `bestvideo+bestaudio` | Download two formats; `Downloader` merges them with ffmpeg |
| `best[height<=720][ext=mp4]` | Multiple filters combine with `&` |
| `best[height!=480]` | Numeric inequality |
| `bestvideo+bestaudio/best` | Fallback: try the left side, then the right |

Multiple filters can be combined with `&`, for example `best[height<=720&ext=mp4]`.
`Downloader.download()` also accepts `progress` as
`callback(downloaded: int, total: int | None, speed: float)` so a host app can
drive its own UI.

For host apps, `Downloader` also takes:

```python
Downloader(
    http=HttpClient(logger=print),   # diagnostics without library-side prints
    max_workers=4,                   # parallel HLS/DASH segment fetches
    cancel_check=lambda: app_stopped,
)
```

`MediaInfo.from_dict()` / `Format.from_dict()` provide a JSON **round trip**;
unknown keys are ignored.

### Errors

All errors derive from `nexdl.NexDLError`:

| Error | When |
|---|---|
| `UnsupportedURL` | No extractor claims the URL |
| `ExtractorError` | Metadata could not be extracted |
| `FormatError` | A format exists but cannot be used (ciphered URL, …) |
| `NetworkError` | HTTP/network failure after retries |
| `DownloadError` | Transfer or manifest handling failed |
| `MergeError` | ffmpeg merge/remux failed |

```python
from nexdl import DownloadError, NexDLError, extract_info

try:
    info = extract_info(url)
except NexDLError as exc:
    print(f"nexdl: {exc}")
```

## Supported sites

| Extractor | Hosts | Method |
|---|---|---|
| `youtube` | `youtube.com`, `youtu.be` | InnerTube player API, pluggable PoToken |
| `tiktok` | `tiktok.com`, `vm/vt.tiktok.com` | Public item-detail endpoint + page fallback |
| `instagram` | `instagram.com` | JSON-LD + public media info API |
| `facebook` | `facebook.com`, `fb.watch` | HTML metadata, `data-video-url`, DASH MPD |
| `dailymotion` | `dailymotion.com`, `dai.ly` | Player metadata endpoint |
| `vimeo` | `vimeo.com`, `player.vimeo.com` | Player config JSON |
| `reddit` | `reddit.com`, `redd.it` | Public `.json` endpoint |
| `twitter` | `twitter.com`, `x.com` | Syndication endpoint, opt-in fallback |
| `bluesky` | `bsky.app` | AT Protocol XRPC |
| `soundcloud` | `soundcloud.com` | public oEmbed + widget stream URL |
| `twitch` | `twitch.tv` | public GraphQL VOD/clip playback URLs |
| `bilibili` | `bilibili.com` | public view + playurl endpoints |
| `generic` | any | JSON-LD, `og:video`, `<video>`/`<source>`, direct media URL |

[`data/sites.json`](data/sites.json) lists host patterns and which sites are
implemented. See [`RESEARCH.md`](RESEARCH.md) for the public endpoints used.

## How it works

```text
URL -> get_extractor() -> InfoExtractor.extract() -> MediaInfo
                                                  |
                                    Downloader.select_formats()
                                                  |
                        HTTP / HLS segments / DASH segments / ffmpeg
```

1. `get_extractor()` picks the first extractor whose `_VALID_URL` matches;
   `GenericIE` is deliberately last.
2. The extractor fetches public metadata and returns one `MediaInfo`. Extractors
   never touch the filesystem.
3. `Downloader` resolves a selector, downloads the chosen format(s) and merges
   with `ffmpeg -c copy` when audio and video are separate.
4. Progress callbacks receive `(downloaded, total, bytes_per_second)`.

Full design notes: [`ARCHITECTURE.md`](ARCHITECTURE.md).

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

Register it in [`nexdl/extractors/__init__.py`](nexdl/extractors/__init__.py)
before `GenericIE`, and add an offline test under [`tests/`](tests/).

### External extractors (plugins)

You don't have to fork NexDL to add a site. Any installed package can advertise
its `InfoExtractor` subclasses under the `nexdl.extractors` entry-point group:

```toml
# your-plugin/pyproject.toml
[project.entry-points."nexdl.extractors"]
my_site = "my_package.extractor:MySiteIE"
```

An entry point may also resolve to a list/tuple of extractor classes. Plugins are
registered before `GenericIE`, and broken or unrelated entry points are skipped.
The registry is assembled at import time, so install plugins before importing
`nexdl`.

### Declarative rules (no Python needed)

Simple sites can be added as a JSON rule in `nexdl/extractors/rules/` — one
generic engine turns it into a real extractor. Copy
[`_template.json`](nexdl/extractors/rules/_template.json) to `my-site.json`,
set `name`, `url_pattern`, public endpoints and dotted JSON paths for fields
and formats. Files starting with `_` are ignored. Rules are registered before
`GenericIE`, and broken rules are reported in `declarative.RULE_LOAD_ERRORS`.
This is the scaling path toward many sites without growing core code.

## Search URLs

YouTube search URLs are resolved into flat entries and then downloaded through
the normal extractor path:

```bash
nexdl --flat-playlist "ytsearch:python tutorials"   # list top 5
nexdl --flat-playlist "ytsearch10:lofi hip hop"     # top 10
nexdl -f best -o "search/%(title)s.%(ext)s" "ytsearch3:lofi"
# also: ytmixed:query (all types), ytchannel:query (channels)
```

```python
from nexdl import search, is_search_url

if is_search_url("ytsearch:lofi"):
    result = search("ytsearch3:lofi")
    for entry in result.entries:
        print(entry["id"], entry["title"], entry["url"])
```

The JSON bridge exposes `POST /search` with `{"url": "ytsearch:...", "opts": {}}`.

## Playlists

`extract_playlist(url)` resolves a YouTube playlist or channel into ordered flat
entries (`id`, `title`, `url`); each entry can then be passed to `extract_info()`
normally. The CLI exposes this as `--flat-playlist`, `--playlist-end`,
`--download-archive` and `--no-playlist`. Archive files hold one video id per
line and are updated thread-safely when `--jobs > 1`.

```python
from nexdl import Downloader, extract_info, extract_playlist

playlist = extract_playlist("https://www.youtube.com/playlist?list=...")
for entry in playlist.entries[:2]:
    info = extract_info(entry["url"])
    Downloader().download(info)
```

## Known limitations

- Encrypted HLS requires a caller-supplied `decrypt_segment` callback; NexDL
  bundles no keys and no crypto dependency.
- Playlist/channel discovery is currently YouTube-only.
- Subtitles are saved as raw VTT (YouTube, Vimeo and pages with `<track>`);
  embedding/transcoding is left to the host app.
- No DRM, subscription or paywall bypass is attempted.
- The advisory lint/type-check CI job is non-blocking until verified on a
  desktop Python (ruff/mypy wheels are unavailable on Android/Termux).

Changes between releases are tracked in [`CHANGELOG.md`](CHANGELOG.md).
Contribution rules are in [`CONTRIBUTING.md`](CONTRIBUTING.md).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Tests are fully offline (fake HTTP clients), so they run on a phone or an
airplane. GitHub Actions runs the same suite on Python 3.10–3.13 for every push
and pull request. The build is standard PEP 517:

```bash
python3 -m pip wheel . --no-deps
```

## Legal / scope

NexDL is an independent implementation intended as a building block for your
own downloader app. It does not bypass subscriptions, DRM or paywalls, and does
not ship any site's private API keys, signing secrets or token generators.
Callers may supply their own PoToken / visitor data through `opts`; NexDL only
forwards values it is given to the public player request.

Released under **GPL-3.0-or-later** — see [`LICENSE`](LICENSE). Because the
license is copyleft, embedding NexDL in another project carries obligations;
review the license before shipping a proprietary app.
