<p align="center">
  <img src="assets/nexdl-logo.png" alt="NexDL" width="720">
</p>

<h1 align="center">NexDL</h1>

<p align="center">
  Clean-room, dependency-free Python library for extracting media metadata and
  downloading videos — built like yt-dlp, with one extractor per site.
</p>

> NexDL was bootstrapped by analysing the public structure of the SnapTube
> 7.67.0 APK (host patterns, manifest flags and publicly discoverable
> endpoints). See [RESEARCH.md](RESEARCH.md). No decompiled code, tokens,
> signing keys or bundled assets from that APK are included.

## Install

```bash
pip install -e .
# or run straight from the checkout:
python3 -m nexdl --help
```

No third-party Python dependencies. `ffmpeg` is optional and only needed for
merging separate audio/video formats; HLS playlists are downloaded segment by
segment in pure Python and remuxed if ffmpeg exists.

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
JSON for a Flutter/Kotlin app through a thin service layer.

## Supported sites

`youtube`, `tiktok`, `instagram`, `facebook`, `dailymotion`, `vimeo`, `reddit`,
`twitter`/`x`, `bluesky`, plus a `generic` fallback for pages with JSON-LD,
`og:video`, `<video>`/`<source>` or direct media URLs.

[data/sites.json](data/sites.json) records the host patterns discovered during
analysis and marks which ones are implemented.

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

Released under the Unlicense — see [LICENSE](LICENSE).
