# Supported sites

This page is generated from [`data/sites.json`](https://github.com/pabitra-senpai/NexDL/blob/main/data/sites.json) at build time.

## Implemented extractors

| Extractor | Hosts | Method |
| --- | --- | --- |
| youtube | `youtube.com`, `m.youtube.com`, `music.youtube.com`, `youtu.be` | InnerTube /youtubei/v1/player (public client context) |
| tiktok | `tiktok.com`, `vm.tiktok.com`, `vt.tiktok.com` | public item-detail endpoint + page fallback |
| instagram | `instagram.com` | page JSON-LD + public media info API |
| facebook | `facebook.com`, `m.facebook.com`, `fb.watch` | HTML metadata, data-video-url, embedded DASH MPD |
| dailymotion | `dailymotion.com`, `dai.ly` | player/metadata/video/<id> |
| vimeo | `vimeo.com`, `player.vimeo.com` | player config JSON |
| reddit | `reddit.com`, `redd.it` | public .json endpoint |
| twitter | `twitter.com`, `x.com` | syndication endpoint, public fallback |
| bluesky | `bsky.app` | public AT Protocol XRPC |
| soundcloud | `soundcloud.com` | public oEmbed + widget stream URL |
| twitch | `twitch.tv` | public GraphQL playbackURLs / clip qualities |
| bilibili | `bilibili.com` | public view + playurl endpoints |
| generic | `any` | JSON-LD / og:video / <video> / direct media regex |

## Realistic future targets

- `ok.ru`
- `kwai.com`
- `snackvideo.com`
- `animeflv.net`
- `spotify.com`
- `deezer.com`
- `tidal.com`
- `shazam.com`

## Other known sites

- YouTube
- Vimeo
- Instagram
- Dailymotion
- Facebook
- Twitter/X
- TikTok
- SoundCloud
- Twitch
- Reddit
- Bluesky
- Bilibili
- Odnoklassniki
- Youku
- iQiyi
- ANIME FLV

Not listed? The `generic` extractor still scans pages for JSON-LD, `og:video`, media elements and direct media URLs. Add a declarative rule with `--update-rules` (see [Adding an extractor](guides/extractors.md)).
