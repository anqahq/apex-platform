> Historical: Conduit was replaced by the Apex AgentRuntime (LangGraph) in E3, see docs/planning/rebuild/E3_AGENT_RUNTIME.md.

# Phase 3.4 — Implementation Plan (PII redaction)

**Spec:** `docs/planning/phases/PHASE_3_ENTERPRISE.md §3.4`
**Status:** Not started
**Prerequisite reading:** `docs/PROJECT_STATE.md`, `CLAUDE.md`,
`apex/src/apex/services/chat_service.py` (the `chat(...)` method — where input/output
redaction wires in), `apex/src/apex/services/guardrail_service.py` (Phase 1.2
community-tier guardrails — PII is the enterprise sibling), and the agent config model
(`apex/src/apex/models/agent.py`).

> **Community vs. Enterprise split.** Phase 1.2 (community) already does input-length
> limits + pattern-based injection detection in `guardrail_service.py`. **3.4
> (enterprise) adds PII detection + redaction** — both regex (fast) and LLM-assisted
> (accurate). Mirror the guardrail wiring pattern; don't fold PII into the community
> guardrail path (it's license-gated and can call an LLM).

> **Never persist what you redacted.** The audit trail records *that* redaction
> happened and *how many* spans per category — never the raw PII values. The whole point
> is to keep PII out of logs and the LLM.

---

## Where it wires into `chat_service.chat(...)`

```
chat(agent, user_message, ...):
  ── pre-LLM:  if agent.pii_input_action != off:
                   result = pii.scan(user_message, cfg)
                   if action == block and result.found: return 400-style refusal
                   if action == redact: user_message = result.redacted
                   audit_redaction(result.summary)        # counts only
  ── [existing RAG + tool + LLM call] ──
  ── post-LLM: if agent.pii_output_action != off:
                   result = pii.scan(assistant_text, cfg)
                   block → replace with safe message; redact → swap in redacted text
                   audit_redaction(result.summary)
  ── return
```

Input redaction happens **before** the message is added to conversation state / sent to
the model; output redaction **before** it's stored in `ChatEvent` / returned.

---

## Dependency order

```
A. Per-agent PII config fields + migration           (no deps)
B. PiiDetector service (regex + LLM modes)            (no deps)
C. PiiRedactor (span replacement)                     (needs B output shape)
D. Redaction audit summary (counts only)              (needs 3.2 AuditLogger ideally)
E. Wire into chat_service (pre + post)                (needs A,B,C)
F. Portal PII settings tab on agent editor            (needs A)
G. Tests                                              (alongside)
```

> **3.2 dependency (soft):** the redaction audit trail is cleanest as an `AuditLog`
> action (`pii.redacted`). If 3.2 isn't merged yet, log to a dedicated lightweight
> `PiiRedactionEvent` or structured logger and migrate later — note the choice in DECISIONS.

---

## A — Per-agent PII config

**File:** `apex/src/apex/models/agent.py` *(extend)* — add columns (or a JSONB
`pii_config` blob; prefer explicit columns for queryability):

```python
pii_input_action:  Mapped[str]   # off | redact | block   (default off)
pii_output_action: Mapped[str]   # off | redact | block   (default off)
pii_categories:    Mapped[list[str]]   # JSONB — enabled categories
pii_custom_patterns: Mapped[list[str]] # JSONB — org/agent regex strings
```

Categories: `email`, `phone`, `credit_card`, `ssn`, `name`, `address`, `custom`.

**Checklist:**
- [ ] Add PII fields to `Agent`; migration with sane defaults (`off`, no PII handling
      unless explicitly enabled — backward compatible).

---

## B — `PiiDetector`

**File:** `apex/src/apex/services/pii_detector.py` *(new)*

```python
@dataclass
class PiiSpan: start: int; end: int; category: str; text: str

class PiiDetector:
    def scan_regex(self, text: str, categories, custom_patterns) -> list[PiiSpan]:
        # email, phone (intl), credit_card (+ Luhn validation), ssn/national-id, custom regex
        ...
    async def scan_llm(self, text: str, categories) -> list[PiiSpan]:
        # send to a cheap model (haiku/flash) via conduit for NER (names, addresses)
        # structured output → spans; merge with regex spans, dedupe overlaps
        ...
    async def scan(self, text, cfg) -> PiiResult:
        spans = self.scan_regex(...)
        if {"name","address"} & set(cfg.categories): spans += await self.scan_llm(...)
        return PiiResult(spans=merge(spans), summary=count_by_category(spans))
```

- **Regex (fast, O(n)):** email, phone, credit card (with **Luhn** check to cut false
  positives), SSN/national-id, plus org custom patterns.
- **LLM (accurate):** names + addresses only (regex is insufficient). Use a cheap model
  via conduit (`model_factory`); enforce a tight timeout and fail-open vs. fail-closed
  per the action (`block` → fail-closed/refuse; `redact` → fail-open is acceptable, log it).
- Merge regex + LLM spans, resolve overlaps (widest span wins).

**Checklist:**
- [ ] `scan_regex` with Luhn-validated card detection + intl phone + custom patterns.
- [ ] `scan_llm` via cheap conduit model, timeout-bounded, structured output → spans.
- [ ] `scan` merges/dedupes; returns spans + per-category counts.

---

## C — `PiiRedactor`

**File:** `apex/src/apex/services/pii_detector.py` (same module) or `pii_redactor.py`

```python
def redact(text: str, spans: list[PiiSpan], mode="tag") -> str:
    # mode=tag → replace each span with [REDACTED:EMAIL] etc.
    # mode=full → replace with [REDACTED]
    # apply right-to-left so indices stay valid
```

**Checklist:**
- [ ] Span replacement (`[REDACTED:CATEGORY]`), applied right-to-left.

---

## D — Redaction audit trail (counts only)

`audit.log(action="pii.redacted", resource_type="conversation", resource_id=conv_id,
payload={"direction": "input", "counts": {"email": 2, "phone": 1}})` — **no raw values**.

**Checklist:**
- [ ] Log redaction counts per category + direction; never the redacted content.

---

## E — Wire into `chat_service`

Inject `PiiDetector`/`PiiRedactor` into `ChatService` (via `build_chat_service`/
`get_chat_service` in `routes/chat.py`). Apply the pre-LLM and post-LLM logic from the
diagram above. `block` returns a refusal payload (HTTP 200 with a safe assistant
message, or a 4xx — match the existing guardrail-block behaviour in `guardrail_service`).

**Checklist:**
- [ ] Pre-LLM input handling (off/redact/block) before state + model call.
- [ ] Post-LLM output handling before persisting `ChatEvent` + returning.
- [ ] `block` behaviour consistent with existing guardrail blocks.

---

## F — Portal PII settings tab

**File:** agent editor `portal/src/app/(dashboard)/agents/[id]/edit/page.tsx` *(extend —
add a "PII / Privacy" tab)* + client method in `portal/src/lib/api/agents.ts`.

- Input action + output action selectors (off/redact/block).
- Category checkboxes; custom-pattern list (validate regex client-side).
- Note that name/address detection uses an LLM (latency/cost implication).

**Checklist:**
- [ ] PII tab: actions, categories, custom patterns.

---

## G — Tests

- **Unit** `tests/unit/services/test_pii_detector.py`: each category detected; Luhn
  rejects invalid card numbers; custom pattern works; LLM mode mocked → name/address spans;
  overlap merge.
- **Unit** `tests/unit/services/test_pii_redactor.py`: correct tags, indices stable.
- **Integration** `tests/integration/services/test_chat_pii.py` (Mock model): input
  `redact` strips PII before the model sees it; `block` refuses; output redaction applied;
  audit logs counts only (no raw values); `off` is a no-op (community unchanged).

---

## Completion criteria

- [ ] Per-agent input/output actions (off/redact/block) enforced around the LLM call.
- [ ] Regex categories (email/phone/card+Luhn/ssn/custom) + LLM categories (name/address).
- [ ] Redaction audit logs counts per category/direction, **never** raw PII.
- [ ] Community guardrail path (1.2) untouched; PII path is enterprise-gated.
- [ ] `docs/PROJECT_STATE.md` Phase 3.4 → ✅; `docs/DECISIONS.md` entry (regex+LLM split;
      Luhn for cards; fail-open vs fail-closed per action; counts-only audit).

---

## Files touched — quick reference

| File | Action |
|------|--------|
| `apex/src/apex/models/agent.py` | Add PII config fields |
| `apex/src/apex/services/pii_detector.py` | New — `PiiDetector` (+ `PiiRedactor`) |
| `apex/src/apex/services/chat_service.py` | Wire pre/post-LLM redaction |
| `apex/src/apex/api/v1/routes/chat.py` | Inject detector/redactor into `build_chat_service` |
| `portal/src/app/(dashboard)/agents/[id]/edit/page.tsx` | PII tab |
| `portal/src/lib/api/agents.ts` | PII config in agent update |
| `docs/PROJECT_STATE.md`, `docs/DECISIONS.md` | Status + decision |
| `alembic/versions/` | Migration (agent PII fields) |
