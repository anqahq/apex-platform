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


class InputBlockedError(ValidationError):
    """The user message was blocked by a guardrail or PII rule (not a runtime failure)."""


class UnprocessableError(ValidationError):
    """Well-formed input that names things which do not exist (HTTP 422)."""


class UnsupportedMediaError(DomainError):
    """Uploaded content type is not allowed."""


class PayloadTooLargeError(DomainError):
    """Uploaded payload exceeds the size limit."""


class ProcessingError(DomainError):
    """Unexpected failure while processing input; message must be client-safe."""


class AuthenticationError(DomainError):
    """Credentials or tokens are missing, invalid or expired."""


class ForbiddenError(DomainError):
    """The caller is known but not allowed to perform the action."""


class TooManyRequestsError(DomainError):
    """The caller is temporarily locked out."""


class ServiceUnavailableError(DomainError):
    """A required backing service is not available."""


class ProviderAuthError(DomainError):
    """The model provider rejected the connection's API key."""

    def __init__(self, connection_name: str) -> None:
        super().__init__(f"The API key for connection {connection_name} was rejected by the provider")
        self.connection_name = connection_name


class ConflictError(DomainError):
    """The request conflicts with the current state of a resource."""


class BadGatewayError(DomainError):
    """An upstream service (the model provider) failed or is unreachable."""
