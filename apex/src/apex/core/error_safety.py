"""Client-safe error messages and log redaction (no provider/internal text reaches clients)."""

import re

from apex.runtime.errors import ProviderError, RuntimeTimeout

_REDACTED = "[REDACTED]"
_PATTERNS = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{4,}"),
    re.compile(r"(?i)([?&](?:api[_-]?key|key|token|access[_-]?token|apikey)=)[^&\s'\"]+"),
    re.compile(r"(?i)\b((?:api[_-]?key|authorization|secret|token)\s*[:=]\s*)[^\s,;&'\"]+"),
    re.compile(r"\b[A-Za-z0-9_-]{32,}\b"),
)


def redact_secrets(text: str) -> str:
    """Mask key-like substrings (Bearer tokens, sk-..., query-string keys, long tokens)."""
    out = _PATTERNS[0].sub(f"Bearer {_REDACTED}", text)
    out = _PATTERNS[1].sub(_REDACTED, out)
    out = _PATTERNS[2].sub(rf"\1{_REDACTED}", out)
    out = _PATTERNS[3].sub(rf"\1{_REDACTED}", out)
    return _PATTERNS[4].sub(_REDACTED, out)


def safe_error_message(exc: BaseException) -> str:
    """Generic message per error class; never includes the exception text."""
    if isinstance(exc, (RuntimeTimeout, TimeoutError)):
        return "The model provider timed out. Please try again."
    if isinstance(exc, ProviderError):
        code = exc.status_code
        if code == 429:
            return "The model provider is rate limiting requests. Please try again later."
        if code in (401, 403):
            return "The model provider rejected the request: authentication or configuration problem."
        if code is not None and code >= 500 or exc.retryable:
            return "The model provider is unavailable. Please try again later."
    return "Agent execution failed. See server logs for details."
