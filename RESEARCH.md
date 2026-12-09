# Research notes — public endpoints & host patterns

These notes summarise the public surface NexDL is built around: player APIs,
metadata endpoints and host patterns. They are facts about publicly reachable
services, not copied source code.

## Design conclusions

Public media metadata is normally exposed in one of three ways:

1. **Player APIs** — a JSON player response containing direct media URLs
   (example: YouTube's InnerTube player endpoint).
2. **Page metadata** — JSON-LD, Open Graph tags, or a JSON blob embedded in the
   HTML (example: Instagram posts, Facebook video pages).
3. **Per-site endpoints** — small public JSON APIs for item details, playlists
   or metadata (examples: TikTok item detail, Dailymotion metadata, Vimeo player
   config, Reddit `.json`, Bluesky XRPC).

NexDL therefore implements (1) in a simplified pluggable form, (2) via
`extractors/generic.py` and site-specific HTML parsing, and (3) with one small
extractor per service.

## Native libraries

Download paths in the wild split into **HTTP progressive** and **HLS/DASH
segment + remux**. NexDL models this with `Format.protocol = https|hls|dash`,
resolves segment URLs in pure Python (including init segments and byte ranges),
and remuxes with ffmpeg when audio and video are separate.

## Public endpoints used

- YouTube: `https://www.youtube.com/youtubei/v1/player`, `/browse`, `/next`,
  `/search`, `https://www.youtube.com/api/jnn/v1/GenerateIT`
- TikTok: `https://www.tiktok.com/api/item/detail/`, `https://t.tiktok.com/api/item/detail`,
  `https://www.tiktok.com/api/reflow/item/detail/`
- Instagram: `https://i.instagram.com/api/v1/feed/reels_media/`,
  `/users/web_profile_info/`, `/media/`, `https://www.instagram.com/api/graphql`
- Twitter: `https://api.twitter.com/2/timeline/conversation/%s.json...`,
  `https://api.twitter.com/1.1/guest/activate.json`
- Reddit: `https://www.reddit.com/%s/.json`
- Dailymotion: `https://www.dailymotion.com/player/metadata/video/`
- Vimeo: `https://player.vimeo.com/video/<id>` / config JSON
- Facebook: `https://www.facebook.com/api/graphql`, `m.facebook.com` DASH manifests
- Bluesky: `https://public.api.bsky.app/xrpc/app.bsky.feed.getPostThread`
- SoundCloud: `https://soundcloud.com/oembed`, `https://w.soundcloud.com/player/`
- Twitch: `https://gql.twitch.tv/gql` (public web client-id)
- Bilibili: `https://api.bilibili.com/x/web-interface/view`, `/x/player/playurl`

NexDL never calls third-party "extract for me" proxy services by default; it
fetches only the public endpoints above. The optional Twitter/X fallback
(`api.vxtwitter.com`) is opt-in via `allow_third_party_fallback=True`.

## Host patterns

`youtube.com`, `youtu.be`, `facebook.com`, `fb.watch`, `x.com`, `twitter.com`,
`tiktok.com`, `instagram.com`, `reddit.com`, `redd.it`, `dailymotion.com`,
`vimeo.com`, `ok.ru`, `kwai.com`, `soundcloud.com`, `spotify.com`, `deezer.com`,
`tidal.com`, `shazam.com`, `animeflv.net`, `pornhub.com`, `xvideos.com`,
`xnxx.com`, `xhamster.com`, `redtube.com`, `mixdrop.ps`, `bsky.app`.

The full supported list is in `data/sites.json`.

## Token handling

No token material is bundled. For YouTube, the API key is read from the watch
page at runtime, and PoToken / visitor data are caller-supplied through
`opts["po_token"]` and `opts["visitor_data"]`. NexDL only forwards values it is
given.

## Scope

NexDL does not bypass subscriptions, DRM or paywalls and ships no private API
keys, signing secrets or token generators.
