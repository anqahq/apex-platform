"""Custom exceptions."""


class QuotaExceeded(Exception):
    """Raised by QuotaService.check() when a monthly org limit is reached."""

    def __init__(self, reset_at: str) -> None:
        super().__init__("Monthly usage quota reached")
        self.reset_at = reset_at


class DomainError(Exception):
    """Base class for errors the API maps to an HTTP status code."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class NotFoundError(DomainError):
    """A requested resource does not exist (or is not visible to the caller)."""


class ValidationError(DomainError):
    """Input is well-formed but not acceptable."""


class UnsupportedMediaError(DomainError):
    """Uploaded content type is not allowed."""


class PayloadTooLargeError(DomainError):
    """Uploaded payload exceeds the size limit."""


class ProcessingError(DomainError):
    """Unexpected failure while processing input; message must be client-safe."""
