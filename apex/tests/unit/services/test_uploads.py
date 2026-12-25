"""Pure upload helpers."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from apex.core.exceptions import (
    PayloadTooLargeError,
    ProcessingError,
    UnsupportedMediaError,
    ValidationError,
)
from apex.services import uploads
from apex.services.uploads import sanitize_filename, validate_upload

MB = 1024 * 1024


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("../../etc/passwd", "passwd"),
        ("my file (1).txt", "my_file__1_.txt"),
        ("a/b/report.pdf", "report.pdf"),
        (None, "upload"),
        ("", "upload"),
    ],
)
def test_sanitize_filename(raw, expected) -> None:
    assert sanitize_filename(raw) == expected


def test_validate_upload_ok_returns_safe_name() -> None:
    assert validate_upload("x y.txt", "text/plain", 10, MB) == "x_y.txt"


def test_validate_upload_rejects_mime() -> None:
    with pytest.raises(UnsupportedMediaError, match="image/png"):
        validate_upload("a.png", "image/png", 10, MB)


def test_validate_upload_rejects_size() -> None:
    with pytest.raises(PayloadTooLargeError):
        validate_upload("a.txt", "text/plain", MB + 1, MB)
    assert validate_upload("a.txt", "text/plain", MB, MB) == "a.txt"


def _file(data=b"hi", ctype="text/plain", name="a.txt"):
    return SimpleNamespace(filename=name, content_type=ctype, read=AsyncMock(return_value=data))


async def test_extract_document_ok() -> None:
    doc = await uploads.extract_document(_file(b"hello"), MB)
    assert doc["content"] == "hello"
    assert doc["source"] == "a.txt"


async def test_extract_document_mime_rejected_before_read() -> None:
    f = _file(ctype="image/png")
    with pytest.raises(UnsupportedMediaError):
        await uploads.extract_document(f, MB)
    f.read.assert_not_awaited()


async def test_extract_document_parse_value_error_is_validation() -> None:
    with patch.object(uploads, "parse_file", AsyncMock(side_effect=ValueError("pypdf internal"))):
        with pytest.raises(ValidationError, match="Could not parse file") as exc:
            await uploads.extract_document(_file(), MB)
    assert "pypdf" not in exc.value.message


async def test_extract_document_rejects_declared_size_before_read() -> None:
    f = _file()
    f.size = MB + 1
    with pytest.raises(PayloadTooLargeError):
        await uploads.extract_document(f, MB)
    f.read.assert_not_awaited()


async def test_extract_document_unexpected_error_is_generic() -> None:
    with patch.object(uploads, "parse_file", AsyncMock(side_effect=RuntimeError("secret"))):
        with pytest.raises(ProcessingError) as exc:
            await uploads.extract_document(_file(), MB)
    assert "secret" not in exc.value.message


async def test_extract_documents_empty() -> None:
    with pytest.raises(ValidationError):
        await uploads.extract_documents([], MB)
