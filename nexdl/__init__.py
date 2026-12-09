"""nexdl — clean-room video metadata extraction and downloading."""

from .bridge import BridgeServer, Job, serve
from .cookies import load_browser_cookies
from .downloader import Downloader, select_formats
from .exceptions import DownloadError, ExtractorError, FormatError, MergeError, NetworkError, UnsupportedURL, NexDLError
from .extractors import (
    EXTRACTORS,
    EXTRACTOR_LOAD_ERRORS,
    extract_info,
    get_extractor,
    list_extractors,
)
from .models import Format, MediaInfo
from .networking import HttpClient
from .playlist import PlaylistInfo, extract_playlist, is_playlist_url
from .version import __version__

__all__ = [
    "__version__",
    "BridgeServer",
    "Job",
    "serve",
    "load_browser_cookies",
    "Downloader",
    "EXTRACTORS",
    "EXTRACTOR_LOAD_ERRORS",
    "Format",
    "HttpClient",
    "MediaInfo",
    "PlaylistInfo",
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
