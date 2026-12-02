"""nexdl — clean-room video metadata extraction and downloading."""

from .downloader import Downloader, select_formats
from .exceptions import DownloadError, ExtractorError, FormatError, MergeError, NetworkError, UnsupportedURL, NexDLError
from .extractors import EXTRACTORS, extract_info, get_extractor, list_extractors
from .models import Format, MediaInfo
from .networking import HttpClient
from .version import __version__

__all__ = [
    "__version__",
    "Downloader",
    "EXTRACTORS",
    "Format",
    "HttpClient",
    "MediaInfo",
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
