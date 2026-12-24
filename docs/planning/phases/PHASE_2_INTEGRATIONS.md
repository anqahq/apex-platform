# Phase 2 — Integration Layer

**Goal:** Make Apex composable. Customers connect it to their existing tools without waiting for built-in integrations.
**Estimated effort:** 2–3 weeks
**Why community tier:** Integrations drive adoption and word-of-mouth. Gating them slows the flywheel.
**Depends on:** [Phase 1.5 — Runtime Exposure & Agent Sessions](PHASE_1_5_RUNTIME_EXPOSURE.md).
1.5 provides the public runtime surface, per-agent tokens, and the agent-session
identity. This phase **builds on that foundation** rather than inventing its own auth —
the widget (2.3) and Slack (2.4) sections below were trimmed accordingly, so the effort
is lower than the original 3–4 weeks.

---

## 2.1 Webhooks

**What:** Fire signed HTTP events to customer-configured URLs when things happen in Apex. Covers 80% of integration needs with one feature — no Slack integration, no PagerDuty integration, no custom connector needed.

**Events:**

| Event | Fired when |
|-------|-----------|
| `conversation.ended` | A chat session ends (user stops sending, or explicit end) |
| `evaluation.run.completed` | An eval run reaches `completed` or `failed` status |
| `evaluation.score.below_threshold` | Any score's avg falls below the org's configured alert threshold |
| `monitoring.error_rate.spike` | Error rate exceeds threshold within a rolling window |
| `agent.updated` | An agent config changes (useful for CI/CD workflows) |
| `quota.threshold_reached` | Token usage reaches 80% or 100% of monthly quota |

### Data model

```python
# Webhook — one configured endpoint per org
Webhook:
  org_id, url, secret (hashed), events: list[str] (JSONB),
  enabled: bool, failure_count: int, last_delivery_at, last_failure_at

# WebhookDelivery — one record per fired event
WebhookDelivery:
  webhook_id, event, payload (JSONB), status (pending|delivered|failed),
  response_code, response_body, attempt_count, delivered_at, next_retry_at
```

### Delivery

- [ ] HMAC-SHA256 signature on every payload — `X-Apex-Signature: sha256=<hex>` header using the webhook secret
- [ ] Delivery via Redis queue (same worker infrastructure as eval) — async, non-blocking
- [ ] Retry on failure: 3 attempts with exponential backoff (1min, 5min, 30min)
- [ ] After 3 failures: mark webhook as `disabled`, increment `failure_count`, fire a `webhook.delivery_failed` event to any other active webhooks
- [ ] Timeout per delivery: 10 seconds

### Tasks

- [ ] `Webhook` and `WebhookDelivery` models + migration
- [ ] `WebhookRepository` — CRUD + list by org + mark delivered/failed
- [ ] `WebhookService` — `fire_event(org_id, event, payload)` — enqueues to Redis; `deliver(delivery_id)` — makes HTTP call
- [ ] Delivery worker — polls Redis queue, calls `deliver()`, handles retries
- [ ] Wire `fire_event` into:
  - `chat_service.py` → `conversation.ended`
  - `evaluation_service.py` → `evaluation.run.completed`, `evaluation.score.below_threshold`
  - `monitoring_service.py` → `monitoring.error_rate.spike`
  - `agents.py` route → `agent.updated`
- [ ] API endpoints: `GET/POST/PATCH/DELETE /webhooks`, `GET /webhooks/{id}/deliveries`, `POST /webhooks/{id}/test` (fires a test event)
- [ ] Portal UI — webhook management page: list webhooks, create with event selector, view delivery history, test button

**Key files:**
```
apex/src/apex/models/webhook.py
apex/src/apex/repositories/webhook_repository.py
apex/src/apex/services/webhook_service.py
apex/src/apex/api/v1/routes/webhooks.py
apex/src/apex/worker.py                          ← add webhook delivery queue
portal/src/app/(dashboard)/settings/webhooks/
```

---

## 2.2 API keys (programmatic access)

**What:** Machine-to-machine auth for the **control plane**. Customers create long-lived,
org-scoped API keys to call the Apex API from scripts, CI/CD pipelines, and internal tools
— without managing JWTs.

> **Two different credentials — don't conflate them.** An org **API key** (this section)
> is for control-plane / management operations (create agents, upload docs, trigger eval
> runs, pull scores). To have an *external product chat with a single agent*, use a
> per-agent **`AgentPublicToken`** from [Phase 1.5](PHASE_1_5_RUNTIME_EXPOSURE.md#152-agent-public-tokens-the-per-agent-credential),
> not an org API key — it's agent-scoped, origin-bound, and rate/cost-capped. The
> `chat:send` scope below is for trusted server-side use by the org itself, not for
> embedding in a public product.

### Data model

```python
ApiKey:
  org_id, user_id (creator), name, key_prefix (first 8 chars, stored plain for display),
  key_hash (bcrypt), scopes: list[str] (JSONB),
  last_used_at, expires_at (nullable), revoked_at (nullable), created_at
```

**Scopes (minimum set):**
- `agents:read`, `agents:write`
- `knowledge:read`, `knowledge:write`
- `evaluation:read`, `evaluation:write`
- `chat:send`
- `monitoring:read`
- `*` (full access, default for admin-created keys)

### Tasks

- [ ] `ApiKey` model + migration
- [ ] `ApiKeyRepository` — create (return plaintext once), get by hash, revoke, list by org
- [ ] Key generation: `apex_` + 32 random URL-safe chars. Store hash only. Return plaintext once on creation.
- [ ] `get_current_user_from_api_key` FastAPI dependency — check `Authorization: Bearer apex_...` header, look up by hash
- [ ] Update `get_current_user_from_token` to try API key if JWT fails (or make a combined dependency)
- [ ] Scope enforcement middleware — check that the key has the required scope for the route
- [ ] Rate limiting for API keys — separate limits from user sessions (higher limits for machine access)
- [ ] API endpoints: `POST /api-keys` (create + return key once), `GET /api-keys` (list), `DELETE /api-keys/{id}` (revoke)
- [ ] Portal UI — API keys page in org settings: create with name + scope selector, list with prefix + last used, revoke

**Key files:**
```
apex/src/apex/models/api_key.py
apex/src/apex/repositories/api_key_repository.py
apex/src/apex/api/dependencies.py
apex/src/apex/api/v1/routes/api_keys.py
portal/src/app/(dashboard)/settings/api-keys/
```

---

## 2.3 Web chat widget

**What:** A `<script>` tag that embeds an Apex agent as a chat bubble on any website. No user account required — anonymous visitors can chat.

> **Foundation provided by Phase 1.5.** The public chat endpoint
> (`POST /api/v1/public/chat`), the per-agent token, and the anonymous agent session
> already exist. This section is now **only the frontend artifact** — the embeddable
> bundle and its config UI. No new auth or endpoint work here.

### Tasks

- [ ] ~~Public chat endpoint~~ — done in [Phase 1.5.6](PHASE_1_5_RUNTIME_EXPOSURE.md#156-public-chat-endpoint). The widget calls `POST /api/v1/public/chat`.
- [ ] ~~Widget token~~ — use an `AgentPublicToken` from [Phase 1.5.2](PHASE_1_5_RUNTIME_EXPOSURE.md#152-agent-public-tokens-the-per-agent-credential) (per-agent, origin-bound). The "Embed & Tokens" agent tab already creates it.
- [ ] **Widget bundle** — standalone React component compiled to a self-contained JS file (`widget.js`):
  - Chat bubble (bottom-right, configurable position)
  - Opens to a chat panel
  - Sends messages to the public chat endpoint
  - Config via `data-` attributes on the script tag: `data-agent-id`, `data-theme`, `data-welcome-message`
- [ ] **Widget build pipeline** — separate `npm run build:widget` that produces `public/widget.js`
- [ ] **CDN delivery** — serve `widget.js` from a CDN or static hosting (S3 + CloudFront)
- [ ] **Portal UI** — "Embed" tab on agent detail page:
  - Shows generated `<script>` tag
  - Theme customization (colors, position, welcome message)
  - Analytics: widget conversation count

**Embed code example:**
```html
<script
  src="https://cdn.apex.ai/widget.js"
  data-agent-id="abc123"
  data-token="apx_pub_..."
  data-welcome-message="Hi! How can I help you today?"
  data-theme="light"
  async
></script>
```

`data-token` is the agent's origin-bound `AgentPublicToken` (Phase 1.5); the widget sends
it to `POST /api/v1/public/chat`.

**Key files:**
```
portal/widget/                      ← new standalone widget bundle (this phase)
portal/src/app/(dashboard)/agents/[id]/  ← embed UI / theming (reuses the 1.5 "Embed & Tokens" tab)
```
Auth, the public endpoint, and the token model are in Phase 1.5 — not rebuilt here.

---

## 2.4 Slack connector

**What:** End users chat with an agent from Slack. Messages are routed through Apex — conversation history, RAG, tools, and evaluation all still work.

> **Uses agent sessions, not org members.** A Slack user is an external end user — map
> them to a [Phase 1.5 agent session](PHASE_1_5_RUNTIME_EXPOSURE.md#153-agent-session-identity-the-runtime-principal)
> (`session_id = slack_user_id`), **never** to an Apex `end_user` member. The connector
> holds a per-agent token and calls the same runtime path as every other channel.

### Tasks

- [ ] **Slack app setup** — OAuth 2.0 app with `app_mentions:read`, `chat:write`, `channels:history` scopes
- [ ] **Webhook receiver** — `POST /integrations/slack/events` — verify Slack signature, handle `app_mention` and `message` events
- [ ] **User mapping** — map the Slack user ID to an **agent session** (`session_id = slack_user_id`) via the agent's public token. Do **not** create an `end_user` org member.
- [ ] **Session mapping** — map Slack thread timestamp to Apex `conversation_id` in Redis (so the thread stays in context)
- [ ] **Response delivery** — post agent response back to Slack thread using `chat.postMessage`
- [ ] **OAuth install flow** — portal "Connect to Slack" button on agent settings → Slack OAuth → store bot token per agent
- [ ] **SlackIntegration model** — agent_id, org_id, slack_team_id, bot_token (encrypted), default_channel, enabled

**Key files:**
```
apex/src/apex/models/integrations.py
apex/src/apex/api/v1/routes/integrations/slack.py
apex/src/apex/services/slack_service.py
portal/src/app/(dashboard)/agents/[id]/  ← integrations tab
```

---

## 2.5 MCP (Model Context Protocol) — future

**What:** Expose Apex agent tools as MCP servers so any MCP-compatible client (Claude Desktop, Cursor, etc.) can invoke them. Also allow Apex agents to call external MCP servers as tools.

**When to build:** After Phase 3, once MCP adoption in enterprise tooling is clearer. Not blocking anything now.

**Why it matters:** MCP is becoming the standard tool protocol for LLM agents. Early support positions Apex as infrastructure-compatible rather than a walled garden.

**Rough scope (for later):**
- Each Apex tool exposes an MCP-compatible endpoint
- `GET /agents/{id}/mcp` returns the MCP server manifest for that agent's tools
- Apex agents can add external MCP server URLs as tool sources in the tool registry
