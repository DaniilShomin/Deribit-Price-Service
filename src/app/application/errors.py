"""Domain and application errors."""


class ApplicationError(Exception):
    """Base class for expected application errors."""


class PriceCollectionError(ApplicationError):
    """Raised when no price could be collected during a scheduled run."""


class InvalidPeriodError(ApplicationError):
    """Raised when a requested time period is incomplete or inverted."""
