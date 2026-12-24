"""Custom exceptions."""


class QuotaExceeded(Exception):
    """Raised by QuotaService.check() when a monthly org limit is reached."""

    def __init__(self, reset_at: str) -> None:
        super().__init__("Monthly usage quota reached")
        self.reset_at = reset_at
