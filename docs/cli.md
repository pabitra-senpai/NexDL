# CLI reference

```
nexdl [options] URL
```

`URL` may be a page/video URL, a search URL (`ytsearch:query`) or a playlist /
channel URL.

## Output & selection

| Flag | Default | Purpose |
|---|---|---|
| `-f`, `-F`, `--format` | `best` | Format selector |
| `-o`, `--output` | `%(title)s-%(id)s.%(ext)s` | Output template |
| `--list-formats` | off | Print formats and exit |
| `--dump-json` | off | Print `to_dict()` as JSON and exit |
| `--info` | off | Print a short summary and exit |
| `--print` | — | Print one field (`title`, `id`, `ext`, `extractor`, `url`, `duration`, `uploader`, `thumbnail`, `timestamp`, `webpage_url`) |
| `-a`, `--batch-file` | — | Read URLs from a file (`#` comments allowed) |
| `--jobs` | `1` | Parallel URLs and HLS/DASH segments |
| `--no-merge` | off | Do not merge separate audio/video |
| `--overwrite` | off | Replace existing files |

Output template fields: `%(id)s`, `%(title)s`, `%(uploader)s`/`%(channel)s`,
`%(ext)s`, `%(extractor)s`, `%(duration)s`, `%(timestamp)s`,
`%(upload_date)s`, `%(playlist_id)s`, `%(autonumber)s`.

## Subtitles & post-processing

| Flag | Default | Purpose |
|---|---|---|
| `--write-subs` | off | Download available subtitle tracks |
| `--sub-langs` | all | Comma-separated language filter |
| `--sub-format` | `vtt` | Saved subtitle extension |
| `--embed-subs` | off | Mux subtitles into the video with ffmpeg |
| `--extract-audio` | off | Extract audio only with ffmpeg |
| `--audio-format` | `mp3` | Audio output format |
| `--write-info-json` | off | Save `<name>.info.json` |
| `--write-thumbnail` | off | Save the thumbnail |
| `--write-description` | off | Save the description |
| `--add-metadata` | off | Write title/artist/chapters with ffmpeg |
| `--embed-thumbnail` | off | Attach the thumbnail with ffmpeg |
| `--convert-format` | — | Remux to another extension |
| `--split-chapters` | off | Split the video by chapters |

## Playlists & search

| Flag | Default | Purpose |
|---|---|---|
| `--flat-playlist` | off | List entries instead of downloading |
| `--playlist-start` | `1` | First entry |
| `--playlist-end` | — | Maximum number of entries |
| `--playlist-items` | — | Specific items (`1,3,5-7`) |
| `--playlist-reverse` | off | Reverse order |
| `--download-archive` | — | Skip ids listed in this file |
| `--no-playlist` | off | Ignore playlist id in a watch URL |

## Network & metadata

| Flag | Default | Purpose |
|---|---|---|
| `--client` | `android` | YouTube client (`android`/`ios`/`web`/`tv`) |
| `--po-token`, `--visitor-data` | — | Caller-supplied YouTube token material |
| `--api-key` | — | Override the public InnerTube key |
| `--user-agent`, `--referer` | — | Override HTTP headers |
| `--add-headers` | — | Extra `KEY:VALUE` header (repeatable) |
| `--cookies` | — | Netscape-format cookie file |
| `--cookies-from-browser` | — | `firefox`/`chrome`/`chromium`/`brave`/`edge` |
| `--browser-profile` | — | Profile for the above |
| `--allow-hosts` | — | Host allowlist (subdomains included) |
| `--proxy` | — | HTTP/HTTPS proxy |
| `--sleep-requests` | `0.0` | Delay before each request |
| `--limit-rate` | — | Max speed (`50K`, `1M`, `2G`) |
| `--timeout` | `20.0` | Network timeout |
| `--no-verify` | off | Disable TLS verification |
| `--fragment-retries` | `2` | HLS/DASH segment retries |
| `--live-duration` | — | Record N seconds from a live stream |
| `--live-poll` | `1.0` | Live playlist poll interval |

## Bridge & diagnostics

| Flag | Default | Purpose |
|---|---|---|
| `--serve` | off | Start the local JSON HTTP bridge |
| `--host` | `127.0.0.1` | Bridge bind host |
| `--port` | `8765` | Bridge bind port |
| `--token` | — | Bearer token for the bridge |
| `--config` | — | Config file (`~/.config/nexdl/config.ini`) |
| `--browser-detect` | off | Headless Chromium media detection (requires Playwright) |
| `--update-rules` | off | Download community declarative rules and exit |
| `--rules-url` | community repo | Base URL for `--update-rules` |
| `--diagnostics` | off | Print retry/plugin diagnostics |
| `-q`, `--quiet` | off | Suppress progress output |
| `--list-extractors` | off | Print registered extractors |
| `--version` | — | Print version |
