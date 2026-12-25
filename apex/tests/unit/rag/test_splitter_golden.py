"""Chunk output must stay byte-identical to what the previous library's splitter produced.

The fixture was generated with the previous library's splitter before it was removed.
"""

import json
from pathlib import Path

import pytest

from apex.rag import Document, split_document, split_text

CASES = json.loads(
    (Path(__file__).parents[2] / "fixtures" / "recursive_splitter_golden.json").read_text()
)


@pytest.mark.parametrize(
    "case", CASES, ids=lambda c: f"{c['name']}-{c['chunk_size']}-{c['chunk_overlap']}"
)
def test_split_text_matches_golden_output(case: dict) -> None:
    chunks = split_text(
        case["text"], chunk_size=case["chunk_size"], chunk_overlap=case["chunk_overlap"]
    )
    assert chunks == case["chunks"]


def test_defaults_are_1000_and_200() -> None:
    text = "word " * 600
    assert split_text(text) == split_text(text, chunk_size=1000, chunk_overlap=200)


def test_empty_text_yields_no_chunks() -> None:
    assert split_text("") == []


@pytest.mark.parametrize("size,overlap", [(0, 0), (10, -1), (10, 10)])
def test_invalid_sizes_raise(size: int, overlap: int) -> None:
    with pytest.raises(ValueError):
        split_text("abc", chunk_size=size, chunk_overlap=overlap)


def test_split_document_copies_metadata_per_chunk() -> None:
    doc = Document(content="a\n\n" * 50, metadata={"source": "s"})
    chunks = split_document(doc, chunk_size=20, chunk_overlap=5)
    assert len(chunks) > 1
    assert all(c.metadata == {"source": "s"} and c.metadata is not doc.metadata for c in chunks)
