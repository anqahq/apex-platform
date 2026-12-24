# Phase 1.5 — Runtime Exposure & Agent Sessions

**Goal:** Make an agent safely reachable by **external, non-employee users** — on the
company's own website, from their backend, or through a channel — without exposing
the control plane and without minting an Apex account per end user.
**Estimated effort:** 2–3 weeks
**Blocks:** Phase 2 (widget, Slack, API keys all build on this), any customer-facing
deployment, multi-product usage of one org's agents.
**Why community tier:** The ability to put an agent in front of real users is the
adoption driver and the source of the data the eval/monitoring loop feeds on.
Gating it kills the flywheel. The *advanced controls* (cost caps, quotas, federated
identity) are what's gated — see [Tier split](#tier-split).

---

## Why this phase exists

Today every route is mounted under one flat `/api/v1` and every one of them sits
behind `get_current_user_from_token` (org-member JWT). The control plane (building,
configuring, evaluating, monitoring) and the runtime (an agent answering a message)
are **indistinguishable at the network level**, and the only identity Apex knows is
an org member. So a self-hosting company that wants external users has only two bad
options: give every customer an org account (security hole), or build their own
proxy that mints service JWTs and manages sessions (re-implementing the platform).

This phase fixes that by drawing **one line inside the application** so the operator
can draw **one line in the network**:

- **Control plane** — the existing `/api/v1` surface. Org-member JWT. Internal. Never
  exposed to end users.
- **Runtime plane** — a new `/api/v1/public` surface. Authenticated by a per-agent
  **public token**, not a user JWT. Reaches exactly one agent. Safe to expose.

`ChatService.chat()` already authorizes by `agent.organization_id` and uses its
`user_id` argument only as a **conversation namespace key** — never as an
authorization principal. So the engine is already identity-agnostic; the work here is
the edge: a public router, a per-agent credential, a generalized principal, and a
per-agent perimeter.

### The agent is the product boundary

The org is the tenant; the **agent is the product**. The public credential is scoped
**per agent, not per org** — that single decision is what makes "one company, many
agents, each in a different product" work cleanly:

| Axis | How per-agent scoping isolates each product |
|------|---------------------------------------------|
| Reach | A token reaches exactly one agent. A leaked Product-A token cannot touch Product B. |
| Cost / rate | Caps are per agent — a runaway in Product A can't drain Product B's budget. |
| Analytics | `ChatEvent` and eval runs already key on `agent_id` → per-product cost/quality for free. |
| Policy | `guardrail_config` is already per agent → per-product safety rules. |
| Conversations | Session principals are minted per token → Product A and B threads never collide. |

External products address an agent **explicitly by id** on the public path, which
sidesteps the existing `is_default` "one agent per org" assumption (that path stays
the internal-employee front door).

---

## 1.5.1 Control-plane / runtime-plane router split

**What:** A separate public router so the operator can expose only the runtime. No
control-plane route is ever reachable from the public surface.

### Tasks

- [ ] New router module `apex/src/apex/api/v1/public/__init__.py` aggregating public
      runtime routes only. Mounted at `/api/v1/public` in `main.py`, **after** the
      existing routers, with no `get_current_user_from_token` dependency.
- [ ] Public router has its own auth dependency (`get_agent_session`, see 1.5.3) — it
      can never resolve an org member.
- [ ] CORS: the public router allows cross-origin requests (validated per token
      origin allowlist, 1.5.2); the control-plane routers stay same-origin/locked.
- [ ] Health/identity endpoint `GET /api/v1/public/agents/{id}/manifest` — returns
      the public-safe agent surface (name, welcome message, accepted MIME types,
      whether attachments are allowed). No system message, no tools, no config.

**Key files:**
```
apex/src/apex/api/v1/public/__init__.py     ← new public router aggregator
apex/src/apex/api/v1/public/chat.py         ← public chat endpoint (1.5.5)
apex/src/apex/api/main.py                    ← mount public router separately
apex/src/apex/core/config.py                 ← public CORS origins / allowlist toggle
```

---

## 1.5.2 Agent public tokens (the per-agent credential)

**What:** A signed, revocable credential bound to **one agent**. A company issues one
or more per agent — one per product, per environment, or per embedding domain.

### Data model

```python
# AgentPublicToken — N per agent, the seam between a product and its agent
AgentPublicToken:
  id, agent_id (FK, indexed), organization_id (denormalized for fast authz),
  name,                          # "producta.com prod", "staging", ...
  token_prefix (plain, display), # first 8 chars, shown in UI
  token_hash (bcrypt),
  allowed_origins: list[str] (JSONB),   # CORS / domain binding; [] = any (discouraged)
  rate_limit_per_min: int | None,       # null = org/agent default
  monthly_token_cap: int | None,        # cost cap; null = uncapped (enterprise to set)
  enabled: bool, last_used_at, revoked_at, created_at
```

### Tasks

- [ ] `AgentPublicToken` model + migration (FK `agent_id ON DELETE CASCADE`).
- [ ] `AgentPublicTokenRepository` — create (return plaintext **once**), get by hash,
      list by agent, revoke. Token format: `apx_pub_` + 32 url-safe chars, store hash
      only.
- [ ] Sign/verify helpers in `apex/src/apex/core/security.py` (reuse bcrypt/secrets
      patterns already there; keep separate from `decode_access_token`).
- [ ] Origin check helper — request `Origin`/`Referer` validated against
      `allowed_origins`; reject with 403 on mismatch.
- [ ] Control-plane CRUD (member-authed, lives on the **private** router):
      `POST/GET/DELETE /api/v1/agents/{id}/public-tokens`.
- [ ] Portal: "Embed & Tokens" tab on the agent detail page — create token (name +
      allowed origins + optional caps), list with prefix + last used, revoke.

**Key files:**
```
apex/src/apex/models/agent_public_token.py
apex/src/apex/repositories/agent_public_token_repository.py
apex/src/apex/core/security.py                       ← token sign/verify
apex/src/apex/api/v1/routes/agents.py                ← token CRUD (private)
portal/src/app/(dashboard)/agents/[id]/              ← Embed & Tokens tab
```

---

## 1.5.3 Agent-session identity (the runtime principal)

**What:** A non-member principal scoped to one agent. It is **not** a `User` and **not**
a role in `ROLE_PERMISSIONS` — it carries zero control-plane rights. It exists only to
namespace a conversation. This replaces the Phase 2 / Slack anti-pattern of creating an
`end_user` org member per external person.

### Model

```python
# Ephemeral — lives in Redis, not a control-plane row.
AgentSession:
  principal: str            # "agent:{agent_id}:sess:{session_id}"
  agent_id, organization_id # resolved from the public token at auth time
  session_id: str           # client-supplied or minted opaque id (e.g. widget visitor)
  token_id                  # which AgentPublicToken minted it (for attribution/revoke)
```

### Tasks

- [ ] `get_agent_session` FastAPI dependency in `apex/src/apex/api/dependencies.py`:
  - Read `Authorization: Bearer apx_pub_...` → look up `AgentPublicToken` by hash.
  - Reject if revoked/disabled, origin mismatch, or agent not found.
  - Read/mint `session_id` (header `X-Apex-Session` or generate one, returned to the
    client). Build the `principal` string.
  - Return an `AgentSession` (agent_id, org_id, principal, token_id). **Never** a
    `User`.
- [ ] Document the invariant: anything reachable with an `AgentSession` is runtime-only.
      Add a test asserting no control-plane route accepts an agent-session token.

**Key files:**
```
apex/src/apex/api/dependencies.py            ← get_agent_session (alongside get_current_user_from_token)
apex/src/apex/storage/conversation_state_store.py  ← principal-keyed sessions (1.5.5)
```

---

## 1.5.4 Per-agent perimeter (rate limit + cost cap)

**What:** External traffic is untrusted and the operator pays the LLM bill. A per-agent
rate limit and token cost cap keep one product (or one abuser) from draining the budget
another product depends on. **Community ships a basic per-agent rate limit; enterprise
adds configurable cost caps + org quotas** (see [Tier split](#tier-split)).

### Tasks

- [ ] `RateLimitService` (Redis sliding window) keyed by `(agent_id, token_id)`. Default
      limit per agent; per-token override from `AgentPublicToken.rate_limit_per_min`.
      Enforced in `get_agent_session` / the public chat route. Returns 429 + headers.
- [ ] Cost accounting: on each `ChatEvent`, increment a Redis monthly counter keyed by
      `(org_id, agent_id)`. Before invoke, if `monthly_token_cap` is set and exceeded,
      reject with 402/429 and fire `quota.threshold_reached` (Phase 2 webhook).
- [ ] `require_enterprise()` guards the **cost-cap and quota config** endpoints/fields;
      the basic rate limit is unguarded (community).

**Key files:**
```
apex/src/apex/services/rate_limit_service.py
apex/src/apex/services/chat_service.py        ← cost counter increment (already records ChatEvent)
apex/src/apex/api/dependencies.py             ← enforce rate limit in get_agent_session
```

---

## 1.5.5 Generalize the runtime principal in ChatService

**What:** `ChatService.chat()` takes `user_id: UUID` today and uses it only as the
conversation-state key. Generalize to a string `principal` so internal (member) and
external (agent-session) callers share one path.

### Tasks

- [ ] `ConversationStateStore.get/set` accept a `principal: str` key instead of
      `user_id: UUID` (internal callers pass `str(user.id)`; runtime passes
      `session.principal`). Update `ConversationStateMetadata` (`user_id` → `principal`,
      keep `agent_id`).
- [ ] `ChatService.chat(...)` — replace `user_id: UUID` with `principal: str`. No other
      logic changes (authz already via `organization_id`; monitoring already principal-free).
- [ ] Existing private chat route passes `str(current_user_id)`; behavior unchanged.
- [ ] Add optional `source` to `ChatEvent` (`portal | widget | api | slack | ...`) +
      `token_id`, so monitoring can attribute traffic per product/channel.

**Key files:**
```
apex/src/apex/services/chat_service.py
apex/src/apex/storage/conversation_state_store.py
apex/src/apex/storage/conversation_state.py   ← metadata field rename + migration of shape
apex/src/apex/models/chat_event.py            ← add source + token_id (nullable) + migration
apex/src/apex/api/v1/routes/chat.py           ← private route passes str(user_id)
```

---

## 1.5.6 Public chat endpoint

**What:** The one runtime endpoint an external client calls. Reuses the entire existing
`ChatService` pipeline — RAG, tools, guardrails, monitoring — unchanged.

### Tasks

- [ ] `POST /api/v1/public/chat` — body `{message, conversation_id?, attachments?}`.
      Auth via `get_agent_session`; `agent_id` comes from the token, never the body.
- [ ] Calls `ChatService.chat(agent_id=session.agent_id,
      organization_id=session.organization_id, principal=session.principal, ...)`.
- [ ] Returns the same response shape as the private route, plus the `session_id` so the
      client can continue the conversation. Echoes `X-Apex-Session`.
- [ ] Guardrails are **enforced, not optional**, on this path — an external agent gets
      prompt-injected on day one (the registry already exists from Phase 1.2).

**Key files:**
```
apex/src/apex/api/v1/public/chat.py
apex/src/apex/api/v1/schemas/chat.py          ← PublicChatRequest/Response
```

---

## 1.5.7 Deployment: division of responsibility

**What:** Make explicit — in shipped docs — what the self-hosting operator owns vs. what
Apex provides. Apex does **not** ship the network perimeter; it ships a surface that is
*safe to expose* plus a reference config.

| Operator owns (infrastructure) | Apex ships (application) |
|--------------------------------|--------------------------|
| TLS, DNS, public domain | The `/api/v1/public` surface, separated from the control plane |
| Reverse proxy / ingress / LB | Per-agent public tokens + scoped agent-session auth |
| Network WAF / DDoS | Per-agent rate limit + cost cap |
| Which services are internet-facing, scaling | Origin allowlisting, the public manifest endpoint |
| Secrets (their LLM keys) | A reference reverse-proxy config exposing **only** `/api/v1/public` |

### Tasks

- [ ] `docs/deployment/EXTERNAL_RUNTIME.md` — the responsibility split + threat model
      (control plane must never be internet-facing).
- [ ] Reference `nginx`/`Caddy` config snippet: route `/api/v1/public/*` to the backend,
      block everything else from the public hostname; keep the control plane on an
      internal hostname/VPN.
- [ ] Note for Cloud SaaS (Phase 4): in the hosted tier Apex **is** the operator and runs
      this exact split — the same code serves both deployment models.

**Key files:**
```
docs/deployment/EXTERNAL_RUNTIME.md
docker-compose.yml                            ← document/optional split of public vs internal exposure
```

---

## 1.5.8 Refactors this lands on Phase 2

Phase 2 currently specs the widget (2.3), API keys (2.2), and Slack (2.4) as independent
features, each inventing its own auth — and 2.4 mints an `end_user` org member per Slack
user. Once this phase lands, those become thin layers on the foundation:

- [ ] **2.3 Widget** — drop the bespoke "widget token"; the widget uses an
      `AgentPublicToken` (1.5.2) and calls `POST /api/v1/public/chat` (1.5.6). The widget
      bundle and embed UI stay Phase 2 work.
- [ ] **2.2 API keys** — org-level machine auth for the **control plane** (create agents,
      pull scores) stays as specced. For *chatting as an external product*, use an
      `AgentPublicToken`, not an org API key. Clarify the two are different credentials.
- [ ] **2.4 Slack** — map the Slack user to an **agent session** (`session_id =
      slack_user_id`), **not** an `end_user` member. Remove the "create or find an Apex
      `end_user`" step.

---

## Tier split

**Community (open, free) — the adoption drivers:**
- Control-plane / runtime split, public router, public manifest
- Agent public tokens (per agent, N tokens, origin allowlist, revoke)
- Agent-session identity + public chat endpoint
- Basic per-agent rate limit
- Reference deployment docs

**Enterprise (gated via `require_enterprise()`) — retention/compliance:**
- Configurable per-agent **cost caps** + org-level **usage quotas** (already listed in
  the enterprise tier of the business strategy)
- **Federated end-user identity** — verify a signed identity from the company's own auth
  (SSO/JWT handshake) so external sessions can be attributed to real customers
- Advanced abuse controls (per-origin anomaly detection, geo/velocity rules)

---

## Definition of done

- An operator can expose `/api/v1/public` and **nothing else** to the internet, and an
  external user can chat with a single named agent using a per-agent token.
- A leaked token for Agent A cannot reach Agent B, the control plane, or any org member
  surface (asserted by test).
- Two agents in one org can power two different products with isolated cost, rate limits,
  conversations, and analytics.
- The internal employee chat path is unchanged (passes `str(user_id)` as principal).
</content>
</invoke>
