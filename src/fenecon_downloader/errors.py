class DownloaderError(Exception):
    """Base error for the downloader."""


class ConfigError(DownloaderError):
    """Raised when configuration is invalid."""


class PortalError(DownloaderError):
    """Raised when the portal interaction fails."""


class DownloadError(DownloaderError):
    """Raised when the file download fails."""


class DuplicateDownloadError(DownloadError):
    """Raised when a file for the target date already exists."""


class NoDataForDateError(DownloadError):
    """Raised when no report is available for the selected date."""


class TransientPortalError(PortalError):
    """Raised for errors where retrying once is reasonable."""
