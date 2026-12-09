# Changelog

The full history lives in the repository's
[CHANGELOG.md](https://github.com/pabitra-senpai/NexDL/blob/main/CHANGELOG.md).

## Unreleased

- Iframe pages now run the full detector chain (obfuscated JS, meta tags,
  inline JSON, JS variables, raw URLs) with the player-page `Referer`, and
  report per-detector counts in diagnostics.

## 0.4.0

Hardened release:

- Deep generic detection (obfuscated JS, API endpoints, JSON blobs, unknown
  iframes, auto embed re-extraction, Referer/Origin, validation/scoring).
- Default AES-128-CBC HLS decryption; clear DRM/bot-protection errors.
- CLI `--detect`, `--validate`, `--no-follow-embeds`, `--cookie-string`,
  `--browser-detect`, `--update-rules`, `--rules-url`.
- HLS variant selection by format id/height/bitrate; YouTube Mix support.
- 16 new offline tests (147 total).

## 0.3.1

Patch release: README logo uses an absolute URL so it renders on PyPI.

## 0.3.0

**Major feature release.** Highlights:

- **Universal media detection** — `GenericIE` scans JSON-LD, meta tags, HTML
  media elements, inline JSON, JavaScript variables, `data-*` attributes,
  iframe embeds and raw URLs; `MediaInfo.embed_urls` surfaces embedded players.
- **Host-app bridge** — `nexdl --serve` exposes `/extract`, `/search`,
  `/download`, `/status`, `/jobs`, `/cancel` over JSON HTTP with CORS and
  optional Bearer auth.
- **Browser cookies** — `--cookies-from-browser firefox|chrome|chromium|brave|edge`
  with a zero-dependency pure-Python AES-128-GCM implementation for Chrome.
- **Search URLs** — `ytsearch:`, `ytsearch10:`, `ytmixed:`, `ytchannel:`.
- **Live recording** — `--live-duration` / `--live-poll` for live HLS and
  dynamic DASH manifests.
- **Three new extractors** — SoundCloud, Twitch and Bilibili.
- **CLI additions** — `--playlist-items`, `--limit-rate`, `--match-title`,
  `--reject-title`, `--fragment-retries`, `--extract-audio`, `--embed-subs`,
  `--split-chapters`, `--config`, ETA in progress output.
- **Model fix** — `MediaInfo.to_dict()` includes `chapters` and `embed_urls`.
- **Packaging** — PyPI trusted-publishing workflow and MkDocs API docs.

## 0.2.0

Subtitles, plugins, playlist support, HLS/DASH segments, post-processing and
sidecars. See the repository changelog for the complete list.
