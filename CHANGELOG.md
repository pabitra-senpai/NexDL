# Changelog

## Unreleased

### Added
- CLI flags: `--download-dir`, `--no-auth`, `--cors-origin`, `--allowed-hosts`
  and `--retries` for bridge limits and network tuning.
- CI: coverage summary on Python 3.13 and a weekly, non-blocking live smoke
  workflow that opens an issue when a scheduled extractor test fails.
- Docs site: generated Supported sites page, Troubleshooting/FAQ, Legal
  disclaimer and a bridge Security section.

### Changed
- Internal: `downloader.py` split into a `downloader/` package (http, hls, dash,
  postprocess); `Downloader` and `select_formats` imports are unchanged. CLI
  option registration is grouped into helper functions. No behavior change.
- HLS/DASH segment fetches now reuse one connection per host per thread when
  using a plain `HttpClient` (no proxy/cookies); benchmark in
  `examples/bench_connection_reuse.py` shows ~5x faster local segment fetches.
- HTTP retries now use exponential backoff with jitter (capped at 30 seconds),
  still honouring `Retry-After`; the count is configurable via `--retries`.
- `data/sites.json` no longer lists dead services or adult/piracy targets.

### Security
- HTTP responses are capped at 32 MiB by default (`HttpClient.max_bytes`), with
  bounded gzip/deflate decompression; streaming downloads are unaffected.
- Bridge: `output` templates must be relative to `--download-dir` (default: cwd).
  Absolute paths and paths escaping the directory are rejected with HTTP 400.
- Bridge (breaking): a random Bearer token is now generated and printed at
  startup when `--token` is omitted; pass `--no-auth` to restore anonymous
  access. Tokens are compared with `hmac.compare_digest`.
- Bridge (breaking): CORS is opt-in via repeatable `--cors-origin`; the wildcard
  origin is gone. Unexpected `Origin`/`Host` headers are rejected (403).
- Bridge (breaking): binding to a non-loopback host now warns and refuses to
  start unless a token is configured (`--no-auth` is rejected).
- Bridge (breaking): private/loopback/link-local fetch targets are blocked by
  default; optional `--allowed-hosts` restricts which hosts may be fetched.

### Fixed
- README no longer shows a broken PyPI downloads badge (shields.io reports
  "package not found" when PyPI has no download statistics); it now uses a
  working GitHub stars badge.
- Type annotations tightened across cookie/browser/generic/CLI code; mypy is
  now a blocking CI check, and Ruff checks a broader rule set.
- README/CONTRIBUTING stale facts corrected; YouTube's built-in key is now
  documented as the public web-client key (not a private secret).
- Downloader no longer swallows unrelated programming errors with broad
  `except Exception` blocks; unavoidable callback failures are logged.
- Unknown iframes now run the full detector chain: obfuscated JS decoding
  (`atob`, eval packers), inline JSON, JS variables, meta tags and raw URLs —
  not just JSON-LD / `<video>` / JSON blobs.
- Formats discovered inside an iframe carry the player page as `Referer` and
  the site origin as `Origin`.
- All page scanning is shared through `_scan_page()` so the main page and
  iframes behave identically; per-detector counts are reported in diagnostics.
- Unknown iframes with no media produce a clear `--browser-detect` hint.

## 0.4.0 — 2026-12-09

### Added
- Hardened generic media detection: obfuscated JS decoding (eval packers,
  `atob`, `\\x`/`\\u` escapes, URL-encoded JSON), JS-discovered API endpoint
  following, recursive inline JSON blob parsing (`__NEXT_DATA__`,
  `__INITIAL_STATE__`), unknown iframe recursion with Referer, auto re-extraction
  of known embeds, default Referer/Origin headers, URL validation and scoring.
- CLI `--detect`, `--validate`, `--no-follow-embeds`, `--cookie-string`.
- Default pure-Python AES-128-CBC HLS decryption (key fetched from playlist URI).
- Clear DRM (Widevine/PlayReady/FairPlay/SAMPLE-AES) and ffmpeg-missing messages.
- HLS variant selection now honours the selected format id/height/bitrate.
- Clear bot-protection (Cloudflare) errors with cookie hints.
- YouTube Mix (`RD...`) playlists use `/next` with a clear fallback message.
- Instagram login-required error now explains how to pass cookies.
- Optional `--browser-detect` (Playwright) for JS-rendered pages.
- Community declarative rules: `--update-rules` / `--rules-url`, user rules dir.

## 0.3.1 — 2026-12-09

### Fixed
- README logo now uses an absolute raw GitHub URL so it renders on PyPI.

## 0.3.0 — 2026-12-09

### Added
- Universal media detection in `GenericIE`: JSON-LD, meta tags, HTML media
  elements, inline JSON, JavaScript variables, `data-*` attributes, iframe
  embeds and raw URL fallback; `MediaInfo.embed_urls` for embedded players.
- JSON HTTP bridge (`nexdl --serve`): `/extract`, `/search`, `/download`,
  `/status`, `/jobs`, `/cancel`, `/health` with CORS and optional Bearer token.
- Browser cookie import (`--cookies-from-browser`) for Firefox/Chrome/Chromium/
  Brave/Edge with a pure-Python AES-128-GCM implementation (zero dependencies).
- Search URLs: `ytsearch:`, `ytsearchN:`, `ytmixed:`, `ytchannel:`; CLI and
  JSON bridge `/search` endpoint.
- Live HLS/DASH recording (`--live-duration`, `--live-poll`) with segment
  polling, deduplication and cancellation.
- Dedicated SoundCloud, Twitch and Bilibili extractors.
- CLI flags: `--playlist-items`, `--limit-rate`, `--match-title`,
  `--reject-title`, `--fragment-retries`, `--extract-audio`, `--audio-format`,
  `--embed-subs`, `--split-chapters`, `--config`, progress ETA.
- `MediaInfo.chapters`/`embed_urls` in `to_dict()`; expanded `--print` fields.
- PyPI trusted-publishing workflow and MkDocs API documentation site.

### Fixed
- `to_dict()` no longer breaks absolute output paths in `format_template`.
- CI matrix limited to Python 3.10–3.13; Python 3.10 test-patch compatibility.
- Underscore prefix on the example declarative rule so it is ignored by loader.

## Earlier additions (pre-release)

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
