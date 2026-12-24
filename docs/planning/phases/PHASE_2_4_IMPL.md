# Phase 2.4 — Implementation Plan (Slack connector)

**Spec:** `docs/planning/phases/PHASE_2_INTEGRATIONS.md §2.4`  
**Status:** Not started  
**Prerequisite reading:** `docs/PROJECT_STATE.md`, `CLAUDE.md`,
`docs/deployment/EXTERNAL_RUNTIME.md`, Phase 1.5 (`AgentSession`, `principal`
conventions, `ChatService.chat(... principal=..., source=...)`).

This document is the agent-executable checklist for Phase 2.4.

> **Slack users are external end users, not org members.** Map a Slack user to a
> Phase 1.5 **agent session** (`session_id = slack_user_id`), giving
> `principal = "agent:{agent_id}:sess:{slack_user_id}"`. **Never** create an
> `end_user` org member. The connector authenticates to the runtime the same way
> every other channel does — it holds the agent's `AgentPublicToken` and calls the
> same `ChatService.chat(...)` path (the public chat endpoint uses today). RAG,
> tools, conversation history, and evaluation all keep working unchanged because the
> principal is the only thing that differs.

---

## Prerequisites (must be done before starting)

| Requirement | Used by | How to get it |
|-------------|---------|---------------|
| Slack app — `client_id`, `client_secret`, `signing_secret` | F (OAuth install), D (signature verification) | Create at https://api.slack.com/apps → "Create New App" → "From scratch". Bot scopes: `app_mentions:read`, `chat:write`, `channels:history`. Enable Event Subscriptions + OAuth. |
| Public-facing URL for `POST /api/v1/integrations/slack/events` | D (live event testing) | `ngrok http 8000` → use the HTTPS URL as the Slack events request URL |
| Public-facing URL for OAuth redirect | F (OAuth callback) | Same ngrok tunnel → add `https://<ngrok>/api/v1/integrations/slack/oauth/callback` as a redirect URL in the Slack app settings |

> You can implement and fully unit-test **A + B + D + E** without any of these. Set
> `SLACK_SIGNING_SECRET=dev-secret` locally and insert a `SlackIntegration` row
> manually to smoke-test the worker. Come back for **F + G** once the Slack app is ready.

---

## Recommended grouping

The plan splits naturally into two independent batches:

**Batch 1 — Message handling core (no Slack credentials needed)**
`A → B → D → E → H1 + H2`
- Model + migration + repository
- Event receiver (signature verification, URL challenge, deduplication, enqueue)
- Slack worker (queue, thread→conversation mapping, ChatService wiring, post reply)
- Refactor `build_chat_service` in `chat.py`
- Docker compose service for the worker
- Unit tests for signature verification and event routing

Everything in Batch 1 is fully testable with mocked Slack API responses. No live Slack workspace needed.

**Batch 2 — OAuth install + portal (requires Slack app + ngrok)**
`F → G → H3`
- OAuth install endpoint + callback (code exchange, token minting, upsert)
- Portal "Integrations" tab + `SlackIntegrationCard`
- Integration tests for install/upsert/org-isolation

Batch 2 is dead code until the Slack app is registered — the OAuth flow can't complete without real credentials. Do this in one sitting once the app is set up.

---

## Architecture at a glance

```
Slack  ──event──▶  POST /api/v1/integrations/slack/events
                        │  1. verify Slack signing secret (X-Slack-Signature)
                        │  2. handle url_verification challenge
                        │  3. dedupe (X-Slack-Retry-Num) + ACK within 3s
                        ▼
                   enqueue {team_id, channel, thread_ts, user, text}  (Redis)
                        ▼
   slack worker  ──▶  resolve SlackIntegration (by team_id) → agent_id, bot_token
                   ──▶  map thread_ts → conversation_id (Redis)
                   ──▶  ChatService.chat(agent_id, text,
                            principal="agent:{agent_id}:sess:{slack_user_id}",
                            conversation_id=..., source="slack")
                   ──▶  Slack chat.postMessage(channel, thread_ts, reply)
```

**Why a worker, not inline:** Slack requires an HTTP 200 ACK within **3 seconds** or
it retries the event. LLM responses take longer than 3s, so the receiver must ACK
immediately and do the actual work asynchronously — exactly the
queue-+-worker pattern already used for eval (`worker.py`) and webhooks
(`webhook_worker.py`).

---

## Dependency order

```
A. SlackIntegration model + migration              (no deps)
B. SlackIntegrationRepository                       (needs A)
C. Bot-token encryption (reuse Fernet helpers)      (no deps — already in security.py)
D. Slack event receiver (verify + ACK + enqueue)    (needs B)
E. Slack queue + slack worker (chat + post reply)   (needs B, D)
F. OAuth install flow (Connect to Slack)            (needs B)
G. Portal — Slack integration tab on agent settings (needs F)
H. Tests                                            (alongside)
```

---

## A — SlackIntegration model + migration

**File:** `apex/src/apex/models/integrations.py` *(new — shared module for channel integrations)*

```python
class SlackIntegration(BaseModel):
    __tablename__ = "slack_integrations"

    agent_id: Mapped[UUID]            # FK agents.id ON DELETE CASCADE, indexed
    organization_id: Mapped[UUID]     # FK organizations.id ON DELETE CASCADE, indexed
    slack_team_id: Mapped[str]        # String(32), indexed — the workspace; unique per agent
    slack_team_name: Mapped[Optional[str]]   # display
    bot_token_encrypted: Mapped[str]  # Fernet-encrypted xoxb- token (see C)
    bot_user_id: Mapped[Optional[str]]        # the bot's own Slack user id (to ignore self-messages)
    public_token_id: Mapped[UUID]     # FK agent_public_tokens.id — the runtime credential used
    default_channel: Mapped[Optional[str]]
    enabled: Mapped[bool]             # default True
```

Notes:
- `slack_team_id` should be unique per `(agent_id, slack_team_id)`; a workspace maps
  to one agent integration. Add a unique constraint.
- `public_token_id` ties the integration to an `AgentPublicToken` created for it at
  install time — the connector uses that token's identity for the runtime call
  (rate/cost caps apply). Storing the id (not the plaintext) is enough since the
  worker calls `ChatService` directly in-process; it does not need the HTTP endpoint.

### A2. Register + migrate
- Import in `models/__init__.py`.
- `alembic revision --autogenerate -m "add_slack_integrations"`.
- Verify FK CASCADEs + unique `(agent_id, slack_team_id)`.

**Checklist:**
- [ ] Create `models/integrations.py` with `SlackIntegration`.
- [ ] Import in `models/__init__.py`.
- [ ] Generate + verify migration.

---

## B — SlackIntegrationRepository

**File:** `apex/src/apex/repositories/slack_integration_repository.py` *(new)*

```python
class SlackIntegrationRepository(BaseRepository[SlackIntegration]):
    async def create(self, **fields) -> SlackIntegration
    async def get_by_team(self, slack_team_id: str) -> SlackIntegration | None   # hot path for events
    async def get_by_agent(self, agent_id: UUID) -> SlackIntegration | None
    async def list_by_org(self, org_id: UUID) -> list[SlackIntegration]
    async def upsert_by_team(self, slack_team_id, **fields) -> SlackIntegration   # re-install
    async def delete(self, integration_id: UUID) -> bool
```

`get_by_team` is called on every inbound event — `slack_team_id` is indexed.

**Checklist:**
- [ ] Create repo with `get_by_team` indexed lookup + `upsert_by_team`.

---

## C — Bot-token encryption

**Reuse existing `encrypt_secret` / `decrypt_secret` from `security.py`** (Fernet,
added in Phase 2.1). The Slack bot token (`xoxb-...`) is recoverable-by-design (we
send it to Slack on every `chat.postMessage`), so symmetric encryption is correct —
same rationale as webhook secrets. No new crypto code.

**Checklist:**
- [ ] Encrypt bot token with `encrypt_secret` on store; `decrypt_secret` on use.

---

## D — Slack event receiver

**File:** `apex/src/apex/api/v1/routes/integrations/slack.py` *(new)*  
**Register:** in `apex/src/apex/api/main.py`, include under `/api/v1`.

### D1. Signature verification

Verify Slack's request signature before doing anything (Slack signing secret from a
new `settings.slack_signing_secret`):

```
basestring = f"v0:{x_slack_request_timestamp}:{raw_body}"
my_sig = "v0=" + hmac_sha256_hex(basestring, slack_signing_secret)
constant-time compare against X-Slack-Signature; reject if timestamp skew > 5 min
```

Add a small helper `verify_slack_signature(...)` (can live in the route module or
`security.py`). Reuse `hmac`/`hashlib` already imported in `security.py`.

### D2. Endpoint

```python
@router.post("/integrations/slack/events")
async def slack_events(request: Request, ...):
    raw = await request.body()
    verify_slack_signature(raw, headers, settings.slack_signing_secret)  # 401 on fail
    payload = json.loads(raw)

    # 1. URL verification handshake (Slack sends this once when you set the URL)
    if payload.get("type") == "url_verification":
        return {"challenge": payload["challenge"]}

    # 2. Dedupe retries — ACK 200 immediately for retries, do not reprocess
    if request.headers.get("X-Slack-Retry-Num"):
        return Response(status_code=200)

    # 3. Only handle real user messages (ignore bot's own + non-message events)
    event = payload.get("event", {})
    if event.get("type") in ("app_mention", "message") and not event.get("bot_id"):
        await enqueue_slack_event(redis, {
            "team_id": payload["team_id"],
            "channel": event["channel"],
            "thread_ts": event.get("thread_ts") or event["ts"],
            "user": event["user"],
            "text": event["text"],
        })

    # 4. ACK within 3s — work happens in the worker
    return Response(status_code=200)
```

**Checklist:**
- [ ] `verify_slack_signature` + `settings.slack_signing_secret`.
- [ ] Handle `url_verification` challenge.
- [ ] Dedupe `X-Slack-Retry-Num`; ignore bot messages (`bot_id`, own `bot_user_id`).
- [ ] Enqueue and ACK 200 fast (no LLM call inline).
- [ ] Register router in `main.py`.

---

## E — Slack queue + worker

### E1. Queue functions

**File:** `apex/src/apex/queue.py` *(modify)* — mirror the webhook queue helpers.

```python
SLACK_EVENT_QUEUE_KEY = "apex:slack:event:queue"

async def enqueue_slack_event(redis, event: dict) -> None:
    await redis.rpush(SLACK_EVENT_QUEUE_KEY, json.dumps(event))

async def dequeue_slack_event(redis, timeout_seconds: int = 5) -> dict | None:
    result = await redis.blpop(SLACK_EVENT_QUEUE_KEY, timeout=timeout_seconds)
    ...  # decode JSON, return dict or None
```

### E2. Thread → conversation mapping

Map Slack `thread_ts` to an Apex `conversation_id` in Redis so a thread keeps context
across turns (TTL aligned with conversation TTL = 1d):

```
key  = f"apex:slack:thread:{team_id}:{thread_ts}"
value = str(conversation_id)         # created on first message in the thread
```

### E3. Worker

**File:** `apex/src/apex/slack_worker.py` *(new)* — pattern mirrors `webhook_worker.py`.

```python
async def run_worker_loop(redis):
    while not _shutdown:
        event = await dequeue_slack_event(redis, timeout_seconds=5)
        if not event:
            continue
        async with AsyncSessionLocal() as session:
            await handle_slack_event(session, redis, event)

async def handle_slack_event(session, redis, event):
    repo = SlackIntegrationRepository(session)
    integ = await repo.get_by_team(event["team_id"])
    if not integ or not integ.enabled:
        return

    # session_id = slack user id → Phase 1.5 agent-session principal (NOT an org member)
    principal = f"agent:{integ.agent_id}:sess:{event['user']}"

    # thread_ts ↔ conversation_id (create on first turn)
    conv_key = f"apex:slack:thread:{event['team_id']}:{event['thread_ts']}"
    conv_id = await redis.get(conv_key)
    conversation_id = UUID(conv_id) if conv_id else uuid4()
    if not conv_id:
        await redis.set(conv_key, str(conversation_id), ex=86400)

    chat_service = build_chat_service(session, redis)   # same wiring as get_chat_service
    result = await chat_service.chat(
        agent_id=integ.agent_id,
        user_message=clean_mention(event["text"], integ.bot_user_id),
        organization_id=integ.organization_id,
        principal=principal,
        conversation_id=conversation_id,
        source="slack",
        token_id=integ.public_token_id,
    )

    bot_token = decrypt_secret(integ.bot_token_encrypted)
    await post_slack_message(bot_token, event["channel"], event["thread_ts"], result["content"])
```

- `clean_mention` strips the `<@BOTID>` prefix from `app_mention` text.
- `post_slack_message` → `httpx.post("https://slack.com/api/chat.postMessage", ...)`
  with `Authorization: Bearer <bot_token>`, body `{channel, thread_ts, text}`.
- `source="slack"` flows into `chat_events.source` (the column already exists from 1.5).

> **Reuse `ChatService` construction.** `get_chat_service` in
> `apex/src/apex/api/v1/routes/chat.py` builds the fully-wired service (RAG, tools,
> guardrails, webhook hooks). Factor its body into a plain
> `build_chat_service(session, redis)` so both the route dep and the worker share it,
> rather than duplicating the wiring.

### E4. docker-compose service

**File:** `docker-compose.yml` *(modify)* — copy the `apex-webhook-worker` block,
rename to `apex-slack-worker`, command `python -m apex.slack_worker`.

**Checklist:**
- [ ] Slack queue helpers in `queue.py`.
- [ ] `slack_worker.py` with `handle_slack_event`.
- [ ] Factor `build_chat_service(session, redis)` shared by route + worker.
- [ ] thread_ts ↔ conversation_id Redis mapping (1d TTL).
- [ ] `post_slack_message` via `chat.postMessage`.
- [ ] `apex-slack-worker` service in `docker-compose.yml`.

---

## F — OAuth install flow

**File:** `apex/src/apex/api/v1/routes/integrations/slack.py` *(same module)*  
**Service:** `apex/src/apex/services/slack_service.py` *(new — OAuth exchange + install)*

### F1. Slack app config (manual, document in deployment guide)

- Create a Slack app; enable Event Subscriptions → request URL
  `https://<host>/api/v1/integrations/slack/events`; subscribe to bot events
  `app_mention`, `message.channels` (or `message.im`).
- Bot scopes: `app_mentions:read`, `chat:write`, `channels:history`.
- OAuth redirect URL → `https://<host>/api/v1/integrations/slack/oauth/callback`.
- Put `client_id`, `client_secret`, `signing_secret` in settings/env.

### F2. Endpoints

```
GET  /api/v1/integrations/slack/install?agent_id=...   (JWT auth)
       → builds Slack OAuth URL with state = signed {agent_id, org_id}; redirects
GET  /api/v1/integrations/slack/oauth/callback?code=&state=
       → exchange code at https://slack.com/api/oauth.v2.access
       → mint an AgentPublicToken for this agent (server-side, no origin binding needed)
       → encrypt bot token; upsert SlackIntegration(team_id, bot_token, bot_user_id,
         public_token_id, agent_id, org_id)
       → redirect back to the portal agent settings with success
```

- `state` must be signed/verified (reuse `hmac_sha256` or a short-lived signed token)
  to prevent CSRF on the callback and to carry which agent the install targets.
- New settings: `slack_client_id`, `slack_client_secret`, `slack_signing_secret`.

**Checklist:**
- [ ] `slack_service.py` — OAuth code exchange + install/upsert.
- [ ] `/install` (JWT) and `/oauth/callback` endpoints with signed `state`.
- [ ] Mint a server-side `AgentPublicToken` for the integration at install.
- [ ] Settings: `slack_client_id`, `slack_client_secret`, `slack_signing_secret`.

---

## G — Portal — Slack integration tab

**File:** agent edit page `portal/src/app/(dashboard)/agents/[id]/edit/page.tsx`
*(extend — add an "Integrations" tab alongside the existing "Embed & Tokens" tab)*  
plus `portal/src/components/agents/SlackIntegrationCard.tsx` *(new)* and
`portal/src/lib/api/integrations.ts` *(new)*.

- **Not connected:** a "Connect to Slack" button (the official Slack button asset) →
  navigates to `GET /api/v1/integrations/slack/install?agent_id=...`.
- **Connected:** show workspace name, default channel, enabled toggle, and a
  "Disconnect" button (DELETE the integration). 
- API client: `getSlackIntegration(agentId)`, `disconnectSlack(integrationId)`,
  `toggleSlack(...)`.

**Checklist:**
- [ ] "Integrations" tab on the agent edit page.
- [ ] Connect button → install URL; connected-state card with disconnect.
- [ ] `integrations.ts` API client.

---

## H — Tests

### H1. Unit — signature verification (D)
`tests/unit/api/test_slack_signature.py`:
- Valid signature passes; tampered body / stale timestamp / wrong secret → reject.

### H2. Unit — event routing (D, E)
`tests/unit/services/test_slack_worker.py` (httpx + Slack API mocked):
- `url_verification` returns the challenge.
- Bot's own message (`bot_id` / matching `bot_user_id`) → ignored, nothing enqueued.
- `app_mention` → enqueues normalized event; `clean_mention` strips `<@BOTID>`.
- `handle_slack_event` calls `ChatService.chat` with
  `principal="agent:{id}:sess:{slack_user}"` and `source="slack"`, then posts the reply.
- Second message in same `thread_ts` reuses the stored `conversation_id`.

### H3. Integration — install/upsert (B, F)
`tests/integration/api/test_slack_install.py` (DATABASE_URL; Slack OAuth mocked):
- OAuth callback creates a `SlackIntegration` with an encrypted bot token + a minted
  `public_token_id`.
- Re-install for the same `team_id` upserts (no duplicate row).
- Org isolation: callback `state` for org A can't attach to org B's agent.

---

## Completion criteria

Before flipping Phase 2.4 in `docs/PROJECT_STATE.md`:

- [ ] An operator clicks "Connect to Slack" on an agent, completes OAuth, and the
      workspace is linked to that agent.
- [ ] `@mention`-ing the bot (or DM) gets an agent reply in the same thread, with
      RAG/tools working; the thread keeps context across turns.
- [ ] The Slack user is represented as an **agent session principal**, never an
      `end_user` org member (verify the conversation's `principal` and that no member row is created).
- [ ] `chat_events` for Slack traffic carry `source="slack"`.
- [ ] Event receiver verifies Slack signatures and ACKs within 3s (work is async).
- [ ] `docs/PROJECT_STATE.md` Phase 2.4 row → ✅.
- [ ] `docs/DECISIONS.md` entry (async worker for the 3s ACK; agent-session principal
      vs. org member; Fernet for bot token reuse; signed OAuth `state`).

---

## Files touched — quick reference

| File | Action |
|------|--------|
| `apex/src/apex/models/integrations.py` | New — `SlackIntegration` |
| `apex/src/apex/models/__init__.py` | Import `SlackIntegration` |
| `apex/src/apex/repositories/slack_integration_repository.py` | New — repo (`get_by_team`, `upsert_by_team`) |
| `apex/src/apex/services/slack_service.py` | New — OAuth exchange + install + post helper |
| `apex/src/apex/api/v1/routes/integrations/slack.py` | New — events receiver + install + callback |
| `apex/src/apex/api/v1/routes/integrations/__init__.py` | New — package init |
| `apex/src/apex/api/main.py` | Register slack router |
| `apex/src/apex/queue.py` | Add slack event queue helpers |
| `apex/src/apex/slack_worker.py` | New — consumes events, calls ChatService, posts reply |
| `apex/src/apex/api/v1/routes/chat.py` | Factor out `build_chat_service(session, redis)` |
| `apex/src/apex/core/config.py` | Add `slack_client_id/secret`, `slack_signing_secret` |
| `apex/src/apex/core/security.py` | Add `verify_slack_signature` (reuse Fernet for bot token) |
| `docker-compose.yml` | Add `apex-slack-worker` service |
| `portal/src/app/(dashboard)/agents/[id]/edit/page.tsx` | Add "Integrations" tab |
| `portal/src/components/agents/SlackIntegrationCard.tsx` | New |
| `portal/src/lib/api/integrations.ts` | New |
| `docs/deployment/EXTERNAL_RUNTIME.md` (or new Slack guide) | Document Slack app setup |
| `docs/PROJECT_STATE.md` | Flip Phase 2.4 row when done |
| `docs/DECISIONS.md` | Append entry |
| `alembic/versions/` | One migration (slack_integrations) |
</content>
