"""Exception hierarchy for nexdl."""


class NexDLError(Exception):
    """Base class for every error raised by nexdl."""


class ExtractorError(NexDLError):
    """Raised when metadata cannot be extracted from a page."""


class UnsupportedURL(ExtractorError):
    """No registered extractor claims the given URL."""


class FormatError(ExtractorError):
    """A media format exists but cannot be used (ciphered, missing URL, ...)."""


class NetworkError(NexDLError):
    """HTTP/network failure after all retries were exhausted."""


class DownloadError(NexDLError):
    """Failure while transferring or merging media."""


class MergeError(DownloadError):
    """ffmpeg-based merge/remux failed."""
