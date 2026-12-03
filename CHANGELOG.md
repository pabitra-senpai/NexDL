# Changelog

## Unreleased

### Added
- Post-processing: `--add-metadata` (title/artist/chapters via ffmetadata),
  `--embed-thumbnail`, `--convert-format`.
- Sidecar files: `--write-info-json`, `--write-thumbnail`, `--write-description`.
- `MediaInfo.chapters` auto-parsed from description timestamp lines.
- Selector DSL: multiple brackets, numeric `!=` and `/` fallback alternatives.
- Declarative extractor engine: JSON rules in `nexdl/extractors/rules/` become
  real `InfoExtractor` subclasses; includes a template and `RULE_LOAD_ERRORS`.
- Generic fallback now discovers media URLs in embedded JSON blobs.

### Fixed
- Unexpected extractor exceptions are wrapped in `ExtractorError` with context.
- Host allowlist is re-checked after HTTP redirects.
- DASH `$Time$` templates now use real segment times instead of `0`.
- Archive files are locked across processes where `fcntl` is available.
- Separate video/audio merges now apply the AAC bitstream filter, matching the
  HLS/DASH remux path.
- `--sub-langs en` also matches `en-US`/`en-GB` tracks.

### Added
- Optional `Format.sha256` verification for progressive downloads.
- `EXTRACTOR_LOAD_ERRORS` diagnostics for broken plugins.
- Opt-in `extractor_retries` with backoff for transient metadata failures.
- `HttpClient.diagnostics`, `--diagnostics` CLI flag and opt-in live smoke tests.
- CI builds/installs the wheel as a smoke step.
- More output-template fields: `%(duration)s`, `%(timestamp)s`,
  `%(upload_date)s`, `%(channel)s`, `%(playlist_id)s`, `%(autonumber)s`.
- YouTube `api_key` override (`--api-key` / `opts["api_key"]`).
- Subtitle tracks from Vimeo `textTracks` and generic `<track>` elements.
- CLI flags `--user-agent`, `--referer`, `--allow-hosts`, `--playlist-start`,
  `--playlist-reverse`; `--dump-json --flat-playlist` returns playlist JSON.
- Per-worker HTTP clients (and cookie jars) for parallel batches; progress
  output is suppressed when batches run in parallel.
- Python 3.14 in the CI matrix, targeted strict MyPy step, four new examples
  and `CONTRIBUTING.md`.

## 0.2.0 — 2026-12-02

### Fixed
- Facebook extractor no longer raises `UnboundLocalError` on pages with JSON-LD.
- `--print url` now prints `webpage_url` instead of an empty string.
- `deflate` responses are decompressed (gzip was already handled).
- `to_dict()` deep-copies formats/subtitles; callers can no longer mutate the
  original `MediaInfo` through the returned dictionary.
- YouTube `format_decipher` signature is detected with `inspect.signature()`
  instead of a broad `TypeError` catch.
- Subtitle reporting reflects files actually written; duplicate languages get
  numbered filenames instead of overwriting each other.
- Caption `name` may be a list of runs, not only a dict.
- YouTube tries the remaining client profiles on recoverable playback errors.

### Added
- Subtitles: YouTube caption tracks in `MediaInfo.subtitles`, `--write-subs`,
  `--sub-langs`, `--sub-format` and `Downloader.download(subtitles=...)`.
- Entry-point plugins: external extractors register under `nexdl.extractors`.
- HTTP client: caller-supplied cookie jar, proxies and per-call timeout.
- `best`/`worst` pair separate video + audio streams when no muxed format matches.
- Bounded-memory parallel HLS/DASH segments and per-segment retries.
- YouTube playlist/channel discovery (`PlaylistInfo`, `extract_playlist`,
  `--flat-playlist`, `--playlist-end`, `--download-archive`, `--no-playlist`).
- Encrypted HLS via caller-supplied `decrypt_segment(data, key_attrs)` callback;
  no keys are bundled and no crypto dependency is added.
- CLI: `--list-extractors`, `--proxy`, `--cookies`, `--add-headers`,
  `--sleep-requests`; batch URL parallelism through `--jobs`.
- Twitter guest-token activation when a caller supplies `twitter_bearer`.
- `py.typed` marker (PEP 561) for downstream type checkers.

### Documentation
- README and ARCHITECTURE updated for all of the above, plus Known limitations.

## 0.1.0 — 2026-12-02

- Initial clean-room release: 9 site extractors plus a generic fallback,
  dataclass API, yt-dlp-like selectors, resumable HTTP, HLS/DASH without
  third-party dependencies, CLI and offline test suite.
