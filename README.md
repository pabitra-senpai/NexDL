<p align="center">
  <img src="assets/nexdl-logo.png" alt="NexDL" width="720">
</p>

<h1 align="center">NexDL</h1>

<p align="center">
  Clean-room, dependency-free Python library for extracting media metadata and
  downloading videos — built like yt-dlp, with one extractor per site.
</p>

> **Why NexDL?** Independent, minimal and easy to extend — one extractor per
> site, zero third-party runtime dependencies, and a clean dataclass-based API
> that any app can build on.

## Install

```bash
pip install -e .
# or run straight from the checkout:
python3 -m nexdl --help
```

No third-party Python dependencies. `ffmpeg` is optional for progressive
downloads, but required when audio and video arrive as separate streams. HLS and
DASH manifests are downloaded segment by segment in pure Python — including HLS
alternate audio renditions and DASH `SegmentTemplate`/`SegmentList` manifests —
then remuxed with ffmpeg when needed. Encrypted playlists are rejected with
`DownloadError` instead of producing a broken file.

## CLI

```bash
# metadata / formats
nexdl --info "https://www.youtube.com/watch?v=..."
nexdl --list-formats "https://www.tiktok.com/@user/video/..."

# download best available
nexdl -f best -o "%(title)s-%(id)s.%(ext)s" "URL"

# best with height <= 720
nexdl -f "best[height<=720]" "URL"

# separate video + audio, then merge with ffmpeg
nexdl -f "bestvideo+bestaudio" "URL"
```

Useful flags: `--dump-json`, `--format`, `--output`, `--no-merge`,
`--overwrite`, `--client android|ios|web|tv`, `--po-token`, `--visitor-data`,
`--quiet`.

## Library

```python
from nexdl import Downloader, extract_info

info = extract_info("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
print(info.title, [(f.format_id, f.height) for f in info.formats])

Downloader().download(info, "clip.%(ext)s", format_spec="best[height<=720]")
```

`MediaInfo` and `Format` are plain dataclasses, so they serialise cleanly to
JSON for a Flutter/Kotlin app through a thin service layer. `to_dict()` now also
includes `description`, `timestamp`, `subtitles` and `availability`.

For YouTube formats whose URLs are signature-ciphered, pass your own solver —
NexDL never bundles a decrypter:

```python
info = extract_info(
    url,
    format_decipher=lambda entry: "https://.../videoplayback?sig=...",
)
```

The callback receives the raw `streamingData` entry (`dict`) and returns a
usable URL (or a dict with a `url` key). Older `callback(url, cipher)` callers
are also accepted. If no callback resolves a ciphered entry, `FormatError` is
raised with a clear message.

## Supported sites

`youtube`, `tiktok`, `instagram`, `facebook`, `dailymotion`, `vimeo`, `reddit`,
`twitter`/`x`, `bluesky`, plus a `generic` fallback for pages with JSON-LD,
`og:video`, `<video>`/`<source>` or direct media URLs.

[data/sites.json](data/sites.json) lists the supported host patterns and marks
which ones are implemented.

Twitter/X uses the public syndication endpoint first. The optional third-party
fallback (`api.vxtwitter.com`) is **disabled by default**; opt in with
`extract_info(url, allow_third_party_fallback=True)`. All `timestamp` values are
Unix seconds, including Instagram and Bluesky.

## Design

See [ARCHITECTURE.md](ARCHITECTURE.md). Short version:

```text
URL -> extractors.get_extractor() -> InfoExtractor.extract() -> MediaInfo
                                                          |
                                            Downloader.select_formats()
                                                          |
                                               HTTP / HLS / ffmpeg
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Tests are fully offline (fake HTTP clients).

## Legal / scope

NexDL is an independent implementation intended as a building block for your
own downloader app. It does not bypass subscriptions, DRM or paywalls, and does
not ship any site's private API keys, signing secrets or token generators.
Callers may supply their own PoToken / visitor data through `opts`; NexDL only
forwards it to the public player request.

Released under **GPL-3.0-or-later** — see [LICENSE](LICENSE). If you embed NexDL
in another project, you must comply with the GPL's copyleft terms.
