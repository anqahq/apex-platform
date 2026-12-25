"""Unit tests for PiiDetector and redact()."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest

from apex.runtime import CompletionResult

from apex.services.pii_detector import PiiDetector, PiiSpan, redact, _luhn_check, _merge_spans


# ── helpers ───────────────────────────────────────────────────────────────────

def _detector() -> PiiDetector:
    return PiiDetector()


def _mock_model(response_text: str):
    """Runtime ModelClient fake whose ``complete`` returns response_text."""
    client = AsyncMock()
    client.complete = AsyncMock(return_value=CompletionResult(text=response_text))
    return client


# ── Luhn ─────────────────────────────────────────────────────────────────────

def test_luhn_valid_visa():
    assert _luhn_check("4111111111111111") is True


def test_luhn_invalid():
    assert _luhn_check("4111111111111112") is False


def test_luhn_valid_amex():
    assert _luhn_check("378282246310005") is True


# ── scan_regex ────────────────────────────────────────────────────────────────

def test_email_detected():
    det = _detector()
    spans = det.scan_regex("Contact alice@example.com for details.", ["email"])
    assert len(spans) == 1
    assert spans[0].category == "email"
    assert spans[0].text == "alice@example.com"


def test_email_not_detected_without_category():
    det = _detector()
    spans = det.scan_regex("Contact alice@example.com for details.", ["phone"])
    assert spans == []


def test_phone_us_detected():
    det = _detector()
    spans = det.scan_regex("Call us at (555) 123-4567.", ["phone"])
    assert len(spans) == 1
    assert spans[0].category == "phone"


def test_phone_intl_detected():
    det = _detector()
    spans = det.scan_regex("UK number: +44 20 1234 5678", ["phone"])
    assert len(spans) == 1


def test_credit_card_valid_detected():
    det = _detector()
    spans = det.scan_regex("Card: 4111111111111111", ["credit_card"])
    assert len(spans) == 1
    assert spans[0].category == "credit_card"


def test_credit_card_invalid_luhn_rejected():
    det = _detector()
    # Change last digit to make it invalid
    spans = det.scan_regex("Card: 4111111111111112", ["credit_card"])
    assert spans == []


def test_ssn_detected():
    det = _detector()
    spans = det.scan_regex("SSN: 123-45-6789", ["ssn"])
    assert len(spans) == 1
    assert spans[0].category == "ssn"


def test_ssn_invalid_rejected():
    det = _detector()
    # 000 area code is invalid
    spans = det.scan_regex("SSN: 000-45-6789", ["ssn"])
    assert spans == []


def test_multiple_categories():
    det = _detector()
    text = "Email: a@b.com  SSN: 123-45-6789"
    spans = det.scan_regex(text, ["email", "ssn"])
    cats = {s.category for s in spans}
    assert cats == {"email", "ssn"}


def test_custom_pattern_works():
    det = _detector()
    spans = det.scan_regex("ID: EMP-12345", ["custom"], custom_patterns=[r"EMP-\d{5}"])
    assert len(spans) == 1
    assert spans[0].category == "custom"


def test_custom_pattern_invalid_skipped():
    det = _detector()
    # Invalid regex should log warning and skip, not raise
    spans = det.scan_regex("some text", ["custom"], custom_patterns=["[invalid"])
    assert spans == []


def test_llm_categories_skipped_in_scan_regex():
    det = _detector()
    spans = det.scan_regex("John Smith lives in New York.", ["name", "address"])
    assert spans == []


# ── span merge ────────────────────────────────────────────────────────────────

def test_merge_non_overlapping():
    spans = [
        PiiSpan(0, 5, "email", "hello"),
        PiiSpan(10, 15, "phone", "world"),
    ]
    merged = _merge_spans(spans)
    assert len(merged) == 2


def test_merge_overlapping_keeps_wider():
    spans = [
        PiiSpan(0, 10, "email", "john@exam"),
        PiiSpan(5, 20, "ssn", "ple.com-xx"),
    ]
    merged = _merge_spans(spans)
    assert len(merged) == 1
    assert merged[0].start == 0
    assert merged[0].end == 20


def test_merge_identical_deduplicated():
    spans = [
        PiiSpan(0, 5, "email", "hello"),
        PiiSpan(0, 5, "phone", "hello"),
    ]
    merged = _merge_spans(spans)
    assert len(merged) == 1


# ── redact ────────────────────────────────────────────────────────────────────

def test_redact_tag_mode():
    text = "Email alice@example.com please."
    spans = [PiiSpan(6, 23, "email", "alice@example.com")]
    result = redact(text, spans)
    assert "alice@example.com" not in result
    assert "[REDACTED:EMAIL]" in result


def test_redact_full_mode():
    text = "Email alice@example.com please."
    spans = [PiiSpan(6, 23, "email", "alice@example.com")]
    result = redact(text, spans, mode="full")
    assert "[REDACTED]" in result
    assert "[REDACTED:EMAIL]" not in result


def test_redact_multiple_spans_indices_stable():
    text = "a@b.com and c@d.com"
    spans = [
        PiiSpan(0, 7, "email", "a@b.com"),
        PiiSpan(12, 19, "email", "c@d.com"),
    ]
    result = redact(text, spans)
    assert "a@b.com" not in result
    assert "c@d.com" not in result
    assert result.count("[REDACTED:EMAIL]") == 2


def test_redact_empty_spans_returns_original():
    text = "No PII here."
    assert redact(text, []) == text


# ── scan_llm ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_scan_llm_finds_name():
    det = _detector()
    llm_resp = json.dumps({"found": [{"category": "name", "value": "Alice Smith"}]})
    model = _mock_model(llm_resp)
    text = "Hello, Alice Smith is calling."
    spans = await det.scan_llm(text, ["name"], model)
    assert len(spans) == 1
    assert spans[0].category == "name"
    assert spans[0].text == "Alice Smith"


@pytest.mark.asyncio
async def test_scan_llm_returns_empty_when_none_found():
    det = _detector()
    model = _mock_model('{"found": []}')
    spans = await det.scan_llm("nothing here", ["name"], model)
    assert spans == []


@pytest.mark.asyncio
async def test_scan_llm_ignores_invalid_categories():
    det = _detector()
    llm_resp = json.dumps({"found": [{"category": "ssn", "value": "123-45-6789"}]})
    model = _mock_model(llm_resp)
    spans = await det.scan_llm("SSN: 123-45-6789", ["name"], model)
    # "ssn" is not a valid LLM category, should be filtered out
    assert spans == []


@pytest.mark.asyncio
async def test_scan_llm_raises_on_invalid_json():
    det = _detector()
    model = _mock_model("not json at all")
    with pytest.raises(RuntimeError, match="invalid JSON"):
        await det.scan_llm("text", ["name"], model)


@pytest.mark.asyncio
async def test_scan_llm_strips_code_fences():
    det = _detector()
    raw = '```json\n{"found": [{"category": "name", "value": "Bob"}]}\n```'
    model = _mock_model(raw)
    spans = await det.scan_llm("Hello Bob!", ["name"], model)
    assert len(spans) == 1
    assert spans[0].text == "Bob"


# ── scan (full) ───────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_scan_no_categories_returns_empty():
    det = _detector()
    result = await det.scan("some text", [])
    assert not result.found
    assert result.summary == {}


@pytest.mark.asyncio
async def test_scan_regex_categories_no_model():
    det = _detector()
    result = await det.scan("Email me at test@test.com", ["email"])
    assert result.found
    assert result.summary == {"email": 1}
    assert "test@test.com" not in result.redacted


@pytest.mark.asyncio
async def test_scan_with_llm_name_detected():
    det = _detector()
    llm_resp = json.dumps({"found": [{"category": "name", "value": "Carol Danvers"}]})
    model = _mock_model(llm_resp)
    result = await det.scan("Patient: Carol Danvers", ["name"], client=model)
    assert result.found
    assert result.summary.get("name") == 1


@pytest.mark.asyncio
async def test_scan_llm_failure_sets_flag_and_fails_open():
    det = _detector()
    model = _mock_model("totally not json")
    result = await det.scan("Patient: John Doe", ["name"], client=model)
    assert result.llm_scan_failed is True
    # Regex found nothing, LLM failed → not found (fail-open for redact action)
    assert not result.found


@pytest.mark.asyncio
async def test_scan_off_skips_pii():
    det = _detector()
    result = await det.scan("test@example.com", ["email"])
    assert result.found
    # No model needed


_ALL = ["phone", "ssn", "credit_card"]


@pytest.mark.parametrize(
    "text",
    [
        "Build 20241225 shipped",
        "version 2024.12.25 released",
        "Order 1234567890 confirmed",
        "ORD-12345678 is late",
    ],
)
def test_build_and_order_numbers_not_phone(text):
    assert PiiDetector().scan_regex(text, ["phone"]) == []


def test_ssn_labelled_only_as_ssn():
    spans = PiiDetector().scan_regex("SSN 123-45-6789", _ALL)
    assert [s.category for s in spans] == ["ssn"]


def test_card_labelled_only_as_card():
    spans = PiiDetector().scan_regex("Card 4111111111111111", _ALL)
    assert [s.category for s in spans] == ["credit_card"]


@pytest.mark.parametrize(
    "text",
    ["+14155552671", "+44 20 1234 5678", "415-555-2671", "415 555 2671", "(415) 555-2671"],
)
def test_real_phone_formats_match(text):
    spans = PiiDetector().scan_regex(f"Call {text} now", ["phone"])
    assert [s.text for s in spans] == [text]
