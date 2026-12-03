"""Iterate a YouTube playlist/channel and download each entry."""

from nexdl import Downloader, extract_info, extract_playlist

URL = "https://www.youtube.com/playlist?list=PL123456789"

playlist = extract_playlist(URL, playlist_end=2)
print(playlist.title or playlist.id)
for number, entry in enumerate(playlist.entries, 1):
    print(entry["title"])
    info = extract_info(entry["url"])
    info.playlist_id = playlist.id
    Downloader().download(
        info,
        f"playlist/%(playlist_id)s/%(autonumber)s-%(title)s.%(ext)s",
        autonumber=number,
    )
