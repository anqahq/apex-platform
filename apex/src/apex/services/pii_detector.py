"""PII detection and redaction — enterprise guardrail path (Phase 3.4)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass

from apex.runtime import ChatMessage, ModelClient

logger = logging.getLogger(__name__)

# ── regex patterns ────────────────────────────────────────────────────────────

_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b")

_PHONE_RE = re.compile(
    r"(?<![\d(])(?:"
    r"\+\d{1,3}[\s.\-]?(?:\(\d{2,4}\)|\d{2,4})[\s.\-]?\d{2,4}[\s.\-]?\d{4}"  # leading +
    r"|\(\d{2,4}\)[\s.\-]?\d{2,4}[\s.\-]?\d{4}"                            # (area) number
    r"|\d{2,4}[\s.\-]\d{2,4}[\s.\-]\d{4}"                                      # separated groups
    r")(?!\d)"
)

# Covers Visa (13/16), Mastercard (16, both ranges), Amex (15), Diners (14), Discover (16)
_CARD_RE = re.compile(
    r"\b(?:"
    r"4\d{12}(?:\d{3})?"
    r"|(?:5[1-5]\d{2}|222[1-9]|22[3-9]\d|2[3-6]\d{2}|27[01]\d|2720)\d{12}"
    r"|3[47]\d{13}"
    r"|3(?:0[0-5]|[68]\d)\d{11}"
    r"|6(?:011|5\d{2})\d{12}"
    r")\b"
)

# US SSN: ddd-dd-dddd with validity exclusions for 000/666/9xx area, 00 group, 0000 serial
_SSN_RE = re.compile(r"\b(?!000|666|9\d{2})\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b")

_CATEGORY_PATTERNS: dict[str, re.Pattern] = {
    "email": _EMAIL_RE,
    "phone": _PHONE_RE,
    "credit_card": _CARD_RE,
    "ssn": _SSN_RE,
}

_LLM_CATEGORIES = frozenset({"name", "address"})
_LLM_TIMEOUT_SECONDS = 8.0


# ── data types ────────────────────────────────────────────────────────────────

@dataclass
class PiiSpan:
    start: int
    end: int
    category: str
    text: str


@dataclass
class PiiResult:
    spans: list[PiiSpan]
    summary: dict[str, int]
    redacted: str
    found: bool
    llm_scan_failed: bool = False


# ── helpers ───────────────────────────────────────────────────────────────────

def _luhn_check(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _drop_covered_phones(spans: list[PiiSpan]) -> list[PiiSpan]:
    """Remove phone spans that overlap a card or SSN span."""
    strong = [s for s in spans if s.category in ("credit_card", "ssn")]
    return [
        s
        for s in spans
        if s.category != "phone" or not any(s.start < o.end and o.start < s.end for o in strong)
    ]


def _merge_spans(spans: list[PiiSpan]) -> list[PiiSpan]:
    """Merge overlapping spans; widest span wins. Returns sorted by start position."""
    if not spans:
        return spans
    sorted_spans = sorted(spans, key=lambda s: (s.start, -(s.end - s.start)))
    merged: list[PiiSpan] = []
    current = sorted_spans[0]
    for span in sorted_spans[1:]:
        if span.start < current.end:
            if span.end > current.end:
                current = PiiSpan(
                    start=current.start,
                    end=span.end,
                    category=current.category,
                    text=current.text,
                )
        else:
            merged.append(current)
            current = span
    merged.append(current)
    return merged


def _count_by_category(spans: list[PiiSpan]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for s in spans:
        counts[s.category] = counts.get(s.category, 0) + 1
    return counts


# ── redactor ──────────────────────────────────────────────────────────────────

def redact(text: str, spans: list[PiiSpan], mode: str = "tag") -> str:
    """Replace each span in text with a redaction placeholder.

    Applies replacements right-to-left so earlier indices remain valid.
    mode="tag"  → [REDACTED:EMAIL]
    mode="full" → [REDACTED]
    """
    chars = list(text)
    for span in sorted(spans, key=lambda s: s.start, reverse=True):
        label = f"[REDACTED:{span.category.upper()}]" if mode == "tag" else "[REDACTED]"
        chars[span.start : span.end] = list(label)
    return "".join(chars)


# ── detector ──────────────────────────────────────────────────────────────────

class PiiDetector:
    """Detects PII via regex (fast) and optional LLM (accurate for names/addresses)."""

    def scan_regex(
        self,
        text: str,
        categories: list[str],
        custom_patterns: list[str] | None = None,
    ) -> list[PiiSpan]:
        spans: list[PiiSpan] = []

        for cat in categories:
            if cat in _LLM_CATEGORIES:
                continue
            pattern = _CATEGORY_PATTERNS.get(cat)
            if pattern is None:
                continue
            for m in pattern.finditer(text):
                if cat == "credit_card":
                    digits = re.sub(r"\D", "", m.group())
                    if not _luhn_check(digits):
                        continue
                spans.append(PiiSpan(start=m.start(), end=m.end(), category=cat, text=m.group()))

        spans = _drop_covered_phones(spans)

        for i, pat_str in enumerate(custom_patterns or []):
            try:
                pat = re.compile(pat_str)
            except re.error:
                logger.warning("Invalid custom PII pattern at index %d, skipping", i)
                continue
            for m in pat.finditer(text):
                spans.append(PiiSpan(start=m.start(), end=m.end(), category="custom", text=m.group()))

        return spans

    async def scan_llm(
        self,
        text: str,
        categories: list[str],
        client: ModelClient,
    ) -> list[PiiSpan]:
        """Use a cheap LLM call (NER) to find names and/or addresses.

        Fails with RuntimeError on timeout or unparseable response so the caller
        can decide whether to fail-open or fail-closed based on the configured action.
        """
        cats_str = " and ".join(categories)
        # Truncate to avoid massive prompts; 3000 chars is generous for NER
        sample = text[:3000]
        prompt = (
            f"Find all personal {cats_str} in the text below. "
            f'Return ONLY valid JSON in this exact format: {{"found": [{{"category": "name", "value": "exact text"}}]}}\n'
            f'Use category "name" for personal names, "address" for physical addresses. '
            f'If nothing is found, return: {{"found": []}}\n\n'
            f"Text:\n{sample}"
        )

        try:
            async with asyncio.timeout(_LLM_TIMEOUT_SECONDS):
                response = await client.complete(
                    [ChatMessage(role="user", content=prompt)], max_tokens=512, temperature=0.0
                )
        except TimeoutError:
            raise RuntimeError("PII LLM scan timed out")

        raw = response.text.strip()
        # Strip markdown code fences if the model wraps its output
        if raw.startswith("```"):
            raw = re.sub(r"^```[a-z]*\n?", "", raw)
            raw = re.sub(r"\n?```$", "", raw)

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"PII LLM returned invalid JSON: {exc}") from exc

        spans: list[PiiSpan] = []
        for item in data.get("found", []):
            cat = str(item.get("category", ""))
            val = str(item.get("value", ""))
            if not val or cat not in _LLM_CATEGORIES:
                continue
            # Find all occurrences of val in the original text
            start = 0
            while True:
                idx = text.find(val, start)
                if idx == -1:
                    break
                spans.append(PiiSpan(start=idx, end=idx + len(val), category=cat, text=val))
                start = idx + 1
        return spans

    async def scan(
        self,
        text: str,
        categories: list[str],
        custom_patterns: list[str] | None = None,
        client: ModelClient | None = None,
    ) -> PiiResult:
        """Full PII scan: regex pass + optional LLM pass for name/address."""
        if not text or not categories:
            return PiiResult(spans=[], summary={}, redacted=text, found=False)

        llm_scan_failed = False
        spans = self.scan_regex(text, categories, custom_patterns)

        llm_cats = list(_LLM_CATEGORIES & set(categories))
        if llm_cats and client is not None:
            try:
                llm_spans = await self.scan_llm(text, llm_cats, client)
                spans = _merge_spans(spans + llm_spans)
            except Exception as exc:
                logger.warning("PII LLM scan failed (logging for fail-open): %s", exc)
                llm_scan_failed = True
                spans = _merge_spans(spans)
        else:
            spans = _merge_spans(spans)

        summary = _count_by_category(spans)
        redacted_text = redact(text, spans)
        return PiiResult(
            spans=spans,
            summary=summary,
            redacted=redacted_text,
            found=bool(spans),
            llm_scan_failed=llm_scan_failed,
        )
