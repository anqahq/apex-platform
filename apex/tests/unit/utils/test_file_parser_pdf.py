"""PDF parsing tests using small PDFs built in-memory."""

import io

import pypdf
import pytest

from apex.utils.file_parser import parse_file, parse_pdf_file


def build_pdf(pages: list[str]) -> bytes:
    """Build a minimal valid text PDF with one Helvetica line per page."""
    n = len(pages)
    objs: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: ("<< /Type /Pages /Kids [%s] /Count %d >>" % (
            " ".join(f"{3 + 2 * i} 0 R" for i in range(n)), n)).encode(),
    }
    font_id = 3 + 2 * n
    for i, text in enumerate(pages):
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
        objs[3 + 2 * i] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Contents {4 + 2 * i} 0 R /Resources << /Font << /F1 {font_id} 0 R >> >> >>"
        ).encode()
        objs[4 + 2 * i] = b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream)
    objs[font_id] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"

    out = bytearray(b"%PDF-1.4\n")
    offsets = {}
    for num in sorted(objs):
        offsets[num] = len(out)
        out += b"%d 0 obj\n%s\nendobj\n" % (num, objs[num])
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for num in sorted(objs):
        out += b"%010d 00000 n \n" % offsets[num]
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def encrypt(pdf: bytes, password: str) -> bytes:
    writer = pypdf.PdfWriter(clone_from=io.BytesIO(pdf))
    writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_plain_text_pdf() -> None:
    assert "Hello Apex" in await parse_pdf_file(build_pdf(["Hello Apex"]))


@pytest.mark.asyncio
async def test_multi_page_pdf_joined_in_order() -> None:
    text = await parse_file(build_pdf(["First page", "Second page", "Third page"]), "doc.pdf")
    assert text.index("First page") < text.index("Second page") < text.index("Third page")


@pytest.mark.asyncio
async def test_encrypted_pdf_fails_cleanly() -> None:
    with pytest.raises(ValueError, match="Failed to parse PDF"):
        await parse_pdf_file(encrypt(build_pdf(["secret"]), "pw"))


@pytest.mark.asyncio
@pytest.mark.parametrize("data", [b"", b"not a pdf at all", b"%PDF-1.4\ngarbage\x00\xff" * 3])
async def test_garbled_input_fails_cleanly(data: bytes) -> None:
    with pytest.raises(ValueError, match="Failed to parse PDF"):
        await parse_pdf_file(data)


@pytest.mark.asyncio
async def test_truncated_pdf_fails_cleanly() -> None:
    pdf = build_pdf(["Hello"])
    with pytest.raises(ValueError, match="Failed to parse PDF"):
        await parse_pdf_file(pdf[: len(pdf) // 2])


@pytest.mark.asyncio
async def test_pdf_pages_capped_and_parsed_off_the_event_loop() -> None:
    import threading
    from unittest.mock import patch

    seen: list[threading.Thread] = []
    original = pypdf.PdfReader

    class Spy(original):  # type: ignore[misc, valid-type]
        def __init__(self, *a, **k):
            seen.append(threading.current_thread())
            super().__init__(*a, **k)

    pdf = build_pdf([f"page{i}" for i in range(5)])
    with patch.object(pypdf, "PdfReader", Spy):
        text = await parse_pdf_file(pdf, max_pages=2)
    assert "page1" in text and "page2" not in text
    assert seen and seen[0] is not threading.main_thread()


@pytest.mark.asyncio
async def test_pdf_error_message_has_no_parser_detail() -> None:
    with pytest.raises(ValueError) as exc:
        await parse_pdf_file(b"not a pdf at all")
    assert str(exc.value) == "Failed to parse PDF file."
