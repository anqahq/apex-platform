"""Document: a piece of text with string metadata."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Document:
    """Content (non-empty) plus metadata."""

    content: str
    metadata: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.content:
            raise ValueError("Document content must not be empty")
