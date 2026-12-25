"""Upload handling: filename sanitizing, validation and text extraction."""

import logging
import os
import re
from typing import Optional, Protocol

from apex.core.exceptions import (
    PayloadTooLargeError,
    ProcessingError,
    UnsupportedMediaError,
    ValidationError,
)
from apex.core.config import settings
from apex.core.error_safety import redact_secrets
from apex.utils.file_parser import parse_file

logger = logging.getLogger(__name__)

# Mirrors what file_parser.py actually handles
ALLOWED_UPLOAD_MIME = frozenset({
    "text/plain",
    "text/markdown",
    "text/x-markdown",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/msword",
})

_SAFE_FILENAME_RE = re.compile(r"[^\w.\-]")


class UploadedFile(Protocol):
    filename: Optional[str]
    content_type: Optional[str]
    size: Optional[int]

    async def read(self) -> bytes: ...


def sanitize_filename(filename: Optional[str]) -> str:
    """Strip path components and replace non-safe characters."""
    return _SAFE_FILENAME_RE.sub("_", os.path.basename(filename or "upload"))


def validate_content_type(safe_name: str, content_type: Optional[str]) -> None:
    if content_type not in ALLOWED_UPLOAD_MIME:
        raise UnsupportedMediaError(
            f"Unsupported file type '{content_type}' for '{safe_name}'. "
            "Allowed: pdf, txt, md, docx."
        )


def validate_size(safe_name: str, size: int, max_bytes: int) -> None:
    if size > max_bytes:
        raise PayloadTooLargeError(
            f"'{safe_name}' exceeds the {max_bytes // (1024 * 1024)} MB upload limit."
        )


def validate_upload(
    filename: Optional[str], content_type: Optional[str], size: int, max_bytes: int
) -> str:
    """Validate MIME type and size; return the sanitized filename."""
    safe_name = sanitize_filename(filename)
    validate_content_type(safe_name, content_type)
    validate_size(safe_name, size, max_bytes)
    return safe_name


async def extract_document(file: UploadedFile, max_bytes: int) -> dict:
    """Validate, read and parse one upload into a `{content, source, metadata}` dict."""
    safe_name = sanitize_filename(file.filename)
    # MIME check before reading, to fail fast
    validate_content_type(safe_name, file.content_type)
    declared_size = getattr(file, "size", None)
    if declared_size is not None:
        validate_size(safe_name, declared_size, max_bytes)
    try:
        data = await file.read()
        # Re-check after reading: the declared size can't be trusted
        validate_size(safe_name, len(data), max_bytes)
        content = await parse_file(
            data, safe_name, file.content_type, max_pdf_pages=settings.max_pdf_pages
        )
    except PayloadTooLargeError:
        raise
    except ValueError as e:
        logger.warning("Failed to parse file %s: %s", safe_name, redact_secrets(str(e)))
        raise ValidationError(f"Could not parse file '{safe_name}'.") from e
    except Exception as e:
        logger.error("Error processing file %s: %s", safe_name, e, exc_info=True)
        raise ProcessingError(f"Error processing file '{safe_name}'.") from e
    return {
        "content": content,
        "source": safe_name,
        "metadata": {"filename": safe_name, "content_type": file.content_type},
    }


async def extract_documents(files: list[UploadedFile], max_bytes: int) -> list[dict]:
    documents = [await extract_document(f, max_bytes) for f in files]
    if not documents:
        raise ValidationError("No valid files were uploaded")
    return documents
