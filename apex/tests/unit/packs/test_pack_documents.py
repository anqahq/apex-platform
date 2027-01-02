"""Pack knowledge files go through the same extractor as uploads, whatever their type."""

from __future__ import annotations

import pytest

from apex.packs.loader import MIME_BY_SUFFIX, PackFile
from apex.services.uploads import ALLOWED_UPLOAD_MIME, extract_documents
from apex.utils.file_parser import parse_file


def test_every_pack_mime_is_on_the_upload_allowlist():
    assert set(MIME_BY_SUFFIX.values()) <= ALLOWED_UPLOAD_MIME


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "mime"), [("a.md", "text/markdown"), ("b.txt", "text/plain"), ("c.md", "text/x-markdown"), ("d.md", None)]
)
async def test_text_documents_are_parsed(name: str, mime: str | None):
    assert await parse_file(b"# Leave\n25 days", name, mime) == "# Leave\n25 days"


@pytest.mark.asyncio
async def test_markdown_pack_file_goes_through_extract_documents():
    files = [PackFile("leave.md", MIME_BY_SUFFIX[".md"], b"# Leave\n25 days")]
    docs = await extract_documents(files, 1024)  # type: ignore[arg-type]
    assert docs[0]["content"] == "# Leave\n25 days" and docs[0]["source"] == "leave.md"
