"""Recursive text splitter (same chunking behaviour Apex ingested with before the LLM library swap)."""

from __future__ import annotations

from apex.rag.document import Document

DEFAULT_SEPARATORS: tuple[str, ...] = ("\n\n", "\n", ". ", " ", "")


def _split_by_characters(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = start + chunk_size
        chunks.append(text[start:end])
        start = end - chunk_overlap if end < len(text) and chunk_overlap > 0 else end
    return chunks


def _merge_chunks(chunks: list[str], chunk_size: int, chunk_overlap: int) -> list[str]:
    if not chunks:
        return []
    merged: list[str] = []
    current = chunks[0]
    for chunk in chunks[1:]:
        if len(current) + len(chunk) > chunk_size:
            merged.append(current)
            current = (current[-chunk_overlap:] + chunk) if chunk_overlap > 0 and current else chunk
        else:
            current += chunk
    if current:
        merged.append(current)
    return merged


def _split_recursive(
    text: str, chunk_size: int, chunk_overlap: int, separators: tuple[str, ...]
) -> list[str]:
    if len(text) <= chunk_size:
        return [text]
    for separator in separators:
        if separator and separator in text:
            parts = [s for s in text.split(separator) if s.strip()]
            if len(parts) > 1:
                pieces: list[str] = []
                for part in parts:
                    if len(part) > chunk_size:
                        pieces.extend(_split_recursive(part, chunk_size, chunk_overlap, separators))
                    else:
                        pieces.append(part)
                return _merge_chunks(pieces, chunk_size, chunk_overlap)
    return _split_by_characters(text, chunk_size, chunk_overlap)


def split_text(
    text: str,
    *,
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
    separators: tuple[str, ...] = DEFAULT_SEPARATORS,
) -> list[str]:
    """Split ``text`` into chunks of at most ~``chunk_size`` characters with overlap."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    if chunk_overlap < 0:
        raise ValueError("chunk_overlap must be non-negative")
    if chunk_overlap >= chunk_size:
        raise ValueError("chunk_overlap must be less than chunk_size")
    if not text:
        return []
    return _split_recursive(text, chunk_size, chunk_overlap, separators)


def split_document(
    text: str | Document, *, chunk_size: int = 1000, chunk_overlap: int = 200
) -> list[Document]:
    """Split a string or Document into Documents; each chunk carries a copy of the metadata."""
    content, metadata = (text.content, text.metadata) if isinstance(text, Document) else (text, {})
    return [
        Document(content=chunk, metadata=dict(metadata))
        for chunk in split_text(content, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
    ]
