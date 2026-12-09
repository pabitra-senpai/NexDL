"""nexdl — clean-room video metadata extraction and downloading."""

from .bridge import BridgeServer, Job, serve
from .browser import detect_media
from .cookies import load_browser_cookies
from .downloader import Downloader, select_formats
from .exceptions import DownloadError, ExtractorError, FormatError, MergeError, NetworkError, UnsupportedURL, NexDLError
from .extractors import (
    EXTRACTORS,
    EXTRACTOR_LOAD_ERRORS,
    BilibiliIE,
    SoundCloudIE,
    TwitchIE,
    extract_info,
    get_extractor,
    list_extractors,
)
from .models import Format, MediaInfo
from .networking import HttpClient
from .playlist import PlaylistInfo, extract_playlist, is_playlist_url
from .rules_update import DEFAULT_RULES_URL, update_rules, user_rules_dir
from .search import SearchInfo, is_search_url, parse_search, search
from .version import __version__

__all__ = [
    "__version__",
    "BridgeServer",
    "Job",
    "serve",
    "BilibiliIE",
    "SoundCloudIE",
    "TwitchIE",
    "load_browser_cookies",
    "detect_media",
    "update_rules",
    "user_rules_dir",
    "DEFAULT_RULES_URL",
    "Downloader",
    "EXTRACTORS",
    "EXTRACTOR_LOAD_ERRORS",
    "Format",
    "HttpClient",
    "MediaInfo",
    "PlaylistInfo",
    "SearchInfo",
    "search",
    "is_search_url",
    "parse_search",
    "extract_playlist",
    "is_playlist_url",
    "DownloadError",
    "ExtractorError",
    "FormatError",
    "MergeError",
    "NetworkError",
    "UnsupportedURL",
    "NexDLError",
    "extract_info",
    "get_extractor",
    "list_extractors",
    "select_formats",
]
