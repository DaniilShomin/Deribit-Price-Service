"""Domain and application errors."""


class ApplicationError(Exception):
    """Base class for expected application errors."""


class PriceCollectionError(ApplicationError):
    """Raised when no price could be collected during a scheduled run."""

    def __init__(self, message: str, *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class InvalidPeriodError(ApplicationError):
    """Raised when a requested time period is incomplete or inverted."""
