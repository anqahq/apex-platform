> Historical: Conduit was replaced by the Apex AgentRuntime (LangGraph) in E3, see docs/planning/rebuild/E3_AGENT_RUNTIME.md.

# Implementation Plan — Chat Attachments

## Goal

Allow operators to configure whether their agent accepts file attachments in chat (images, PDFs, etc.). End users only see the upload button when the agent they're talking to explicitly supports it. Operators control which MIME types are allowed.

---

## Design Decisions

| Decision | Choice | Reason |
|---|---|---|
| Config storage | New `accepted_mime_types` column on `agents` | First-class feature, not a bag-of-config value |
| Transport format | Base64-in-JSON | Consistent with existing JSON API; avoids multipart complexity |
| PDF handling | Pass as image (page screenshot) or raw base64 | LLM providers accept base64 PDFs via Anthropic; flag as `application/pdf` |
| Scope | Consumer chat + Test Agent page | Operator-facing pages only show the toggle in agent config |
| UI control | File input hidden unless `accepted_mime_types` is non-empty | No upload button = no confusion for end users |

---

## Layers Affected

```
Agent config form (portal)
    ↓  accepted_mime_types toggle + MIME picker
Agent API schemas (apex)
    ↓  AgentCreate / AgentUpdate / AgentResponse
Agent ORM model (apex)
    ↓  accepted_mime_types column
Alembic migration
    ↓
ChatRequest schema (apex)
    ↓  attachments: list[Attachment]
Chat route (apex)
    ↓  pass attachments to service
Chat service (apex)
    ↓  convert to conduit ImageBlock / content blocks
conduit (already supports ImageBlock + base64 ImageSource)
    ↓  no changes needed
Consumer chat + Test Agent UI (portal)
    ↓  upload button, preview, send as base64
```

---

## Step 1 — Agent Model

**File**: `apex/src/apex/models/agent.py`

Add one column:

```python
accepted_mime_types: Mapped[list[str] | None] = mapped_column(
    ARRAY(String),
    nullable=True,
    default=None,
)
```

`None` = attachments disabled. Non-empty list = enabled, restricted to those types.

Common values: `["image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf"]`

---

## Step 2 — Alembic Migration

```bash
poetry run alembic revision --autogenerate -m "add accepted_mime_types to agents"
```

Verify the generated migration adds:
```sql
ALTER TABLE agents ADD COLUMN accepted_mime_types VARCHAR[] DEFAULT NULL;
```

---

## Step 3 — Agent Pydantic Schemas

**File**: `apex/src/apex/api/v1/schemas/agents.py`

Add to `AgentCreate`, `AgentUpdate`, and `AgentResponse`:

```python
accepted_mime_types: list[str] | None = Field(
    None,
    description="MIME types accepted as attachments. None = disabled.",
    examples=[["image/jpeg", "image/png", "application/pdf"]],
)
```

No validation beyond Pydantic — the frontend controls the allowed set via a picker.

---

## Step 4 — Chat Request Schema

**File**: `apex/src/apex/api/v1/schemas/chat.py`

Add an `Attachment` model and extend `ChatRequest`:

```python
class Attachment(BaseModel):
    filename: str
    media_type: str  # e.g. "image/png", "application/pdf"
    data: str        # base64-encoded content

class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1)
    conversation_id: UUID | None = None
    attachments: list[Attachment] = Field(default_factory=list)
```

Validation: `media_type` must be in a known safe set (reject arbitrary binary).

---

## Step 5 — Chat Service

**File**: `apex/src/apex/services/chat_service.py`

Update the `chat()` method signature:

```python
async def chat(
    self,
    agent_id: UUID,
    user_message: str,
    organization_id: UUID,
    user_id: UUID,
    conversation_id: UUID | None = None,
    attachments: list[dict] | None = None,
) -> dict:
```

Convert attachments to conduit content blocks before building the `ConduitMessage`:

```python
from conduit.schema.messages import ImageBlock, ImageSource, TextBlock

def _build_content_blocks(message: str, attachments: list[dict]) -> list:
    blocks = [TextBlock(text=message)]
    for att in attachments:
        if att["media_type"].startswith("image/") or att["media_type"] == "application/pdf":
            blocks.append(ImageBlock(
                source=ImageSource(
                    type="base64",
                    data=att["data"],
                    media_type=att["media_type"],
                )
            ))
    return blocks
```

Use `blocks` as the `content` of the user `ConduitMessage` when attachments are present; fall back to plain string when not.

Also add a guard: if `agent.accepted_mime_types` is `None` or empty, reject requests that include attachments with a `400`.

---

## Step 6 — Chat Route

**File**: `apex/src/apex/api/v1/routes/chat.py`

Pass `attachments` from `ChatRequest` down to the service:

```python
response = await chat_service.chat(
    agent_id=agent_id,
    user_message=chat_request.message,
    organization_id=organization_id,
    user_id=user_id,
    conversation_id=chat_request.conversation_id,
    attachments=[a.model_dump() for a in chat_request.attachments],
)
```

No other changes to the route layer.

---

## Step 7 — Frontend: Agent Config Form

**Files**:
- `portal/src/app/(dashboard)/agents/new/page.tsx`
- `portal/src/app/(dashboard)/agents/[id]/edit/page.tsx`

Add an "Attachments" section to the agent form:

- **Toggle**: "Allow file attachments in chat" (`accepted_mime_types` null vs non-empty)
- **Checkbox group** (shown when enabled): image/jpeg, image/png, image/webp, image/gif, application/pdf
- Default when enabling: all image types pre-checked, PDF unchecked

Update the `Agent` TypeScript type in `portal/src/lib/types/` to include:
```ts
accepted_mime_types: string[] | null
```

---

## Step 8 — Frontend: Chat API Client

**File**: `portal/src/lib/api/chat.ts`

Update `sendMessage` to accept optional attachments:

```ts
export type Attachment = {
  filename: string
  media_type: string
  data: string  // base64
}

sendMessage: (
  agentId: string,
  message: string,
  conversationId?: string | null,
  attachments?: Attachment[],
) =>
  apiClient.post(`/agents/${agentId}/chat`, {
    message,
    ...(conversationId ? { conversation_id: conversationId } : {}),
    ...(attachments?.length ? { attachments } : {}),
  }),
```

---

## Step 9 — Frontend: ConsumerChat Component

**File**: `portal/src/components/chat/ConsumerChat.tsx`

Changes:
1. Read `agent.accepted_mime_types` from the loaded agent
2. Render a paperclip / upload button only when `accepted_mime_types` is non-empty
3. Use a hidden `<input type="file" accept={...}>` wired to the button
4. On file select: read as base64 (`FileReader.readAsDataURL`), strip the data URL prefix, push to a local `attachments` state
5. Show thumbnail/filename previews above the input
6. On send: pass `attachments` to `chatApi.sendMessage`, then clear attachment state
7. Show user message with attachment pill ("📎 image.png") in the message list

---

## Step 10 — Frontend: Test Agent Page

**File**: `portal/src/app/(dashboard)/test-agent/page.tsx`

Same upload logic as ConsumerChat but simpler — already a dev tool, so no need for polished previews. Add the upload button conditionally on `agent.accepted_mime_types`.

---

## File Checklist

| File | Change |
|---|---|
| `apex/src/apex/models/agent.py` | Add `accepted_mime_types` column |
| `apex/alembic/versions/XXX.py` | Migration (autogenerated) |
| `apex/src/apex/api/v1/schemas/agents.py` | Add field to Create/Update/Response |
| `apex/src/apex/api/v1/schemas/chat.py` | Add `Attachment` model + `attachments` to `ChatRequest` |
| `apex/src/apex/services/chat_service.py` | Accept + convert attachments to conduit blocks |
| `apex/src/apex/api/v1/routes/chat.py` | Pass attachments to service |
| `portal/src/lib/types/` | Add `accepted_mime_types` to Agent type |
| `portal/src/lib/api/chat.ts` | Extend `sendMessage` |
| `portal/src/app/(dashboard)/agents/new/page.tsx` | Add attachments config section |
| `portal/src/app/(dashboard)/agents/[id]/edit/page.tsx` | Add attachments config section |
| `portal/src/components/chat/ConsumerChat.tsx` | Upload button + attachment preview + send |
| `portal/src/app/(dashboard)/test-agent/page.tsx` | Upload button (lighter version) |

---

## What We're NOT Doing

- **No file storage** — attachments are base64 inline, not persisted. If history replay needs them, that's a separate feature.
- **No size validation on the server beyond payload limits** — FastAPI's default body limit applies. Add per-file size cap only if needed.
- **No PDF-to-text extraction** — pass raw PDF bytes to the LLM (Anthropic supports it natively). OCR pipeline is out of scope.
- **No streaming** — existing non-streaming chat path is unchanged.
