# External Runtime Deployment

How to expose `/api/v1/public` to the internet while keeping the control plane private.

---

## Responsibility split

| Surface | Auth | Audience | Risk profile |
|---------|------|----------|--------------|
| `/api/v1/*` | JWT (org-member) | Internal portal, employees | High privilege — full CRUD |
| `/api/v1/public/*` | `apx_pub_` bearer token | External products, end users | Zero org rights — one agent, rate-limited |

The public plane is intentionally narrow: it can only chat and read a manifest. It cannot read org data, create resources, or affect other agents.

---

## Threat model

| Threat | Mitigation |
|--------|------------|
| Token theft | Tokens are HMAC-SHA256 indexed for fast lookup; only the bcrypt hash is stored. Revoke instantly from the portal. |
| Brute-force token guessing | 32 bytes of random entropy + HMAC lookup key — 2^256 search space, effectively unguessable. |
| Cross-origin abuse | `allowed_origins` CORS allowlist per token; empty = any origin (dev only). |
| Replay / abuse | Fixed-window rate limit (configurable per token, default from `public_chat_rate_limit_per_min`); `Retry-After` header on 429. |
| Enumeration via timing | Token lookup uses constant-time HMAC comparison; no bcrypt on the hot path. |
| Session fixation | `X-Apex-Session` ID is generated server-side or validated client-supplied; never trusted for auth, only for conversation routing. |
| Control-plane leakage | `AgentSession` has `agent_id` / `organization_id` / `principal` only — zero JWT claims, cannot call control-plane dependencies. |

---

## nginx reference config

```nginx
server {
    listen 443 ssl;
    server_name api.yourproduct.com;

    # ── Public runtime — internet-facing ─────────────────────────────────────
    location /api/v1/public/ {
        proxy_pass http://apex:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;

        # CORS pre-flight (the app layer enforces origin allowlist per token)
        if ($request_method = OPTIONS) {
            add_header Access-Control-Allow-Origin  $http_origin always;
            add_header Access-Control-Allow-Methods "POST, GET, OPTIONS" always;
            add_header Access-Control-Allow-Headers "Authorization, Content-Type, X-Apex-Session" always;
            add_header Access-Control-Max-Age 86400;
            return 204;
        }
    }

    # ── Control plane — internal / VPN only ──────────────────────────────────
    # Do NOT expose /api/v1/* publicly. Use a separate internal load-balancer
    # or an allow-list:
    location /api/v1/ {
        allow 10.0.0.0/8;   # VPN / internal CIDR
        deny  all;
        proxy_pass http://apex:8000;
    }
}
```

### Caddy equivalent

```caddy
api.yourproduct.com {
    # Public runtime
    handle /api/v1/public/* {
        reverse_proxy apex:8000
    }

    # Control plane — require client cert or restrict to internal IP
    handle /api/v1/* {
        @internal remote_ip 10.0.0.0/8
        handle @internal {
            reverse_proxy apex:8000
        }
        respond "Forbidden" 403
    }
}
```

---

## Web chat widget

The web chat widget is a self-contained `<script>` tag that adds a chat bubble to any third-party page. It calls `POST /api/v1/public/chat` directly from the visitor's browser.

### 1. Build the widget

The widget bundle is not committed to the repo — build it once before each deployment:

```bash
cd portal && npm run build:widget
# Output: portal/public/widget.js (~150 kB raw, ~48 kB gzip)
```

Next.js serves `portal/public/widget.js` statically at `https://<portal-host>/widget.js`.

### 2. Create a token

In the portal: **Agents → [your agent] → Edit → Embed & Tokens → New token**

Set `allowed_origins` to the exact origin(s) of the page that will embed the widget (e.g. `https://yourproduct.com`). Leave empty only in local dev — the origin check is the security boundary.

The token (`apx_pub_...`) is shown exactly once on creation. The Embed snippet is generated inline immediately after creation.

### 3. Embed on your page

Paste the generated `<script>` tag into your HTML before `</body>`:

```html
<script
  src="https://<portal-host>/widget.js"
  data-agent-id="<agent-uuid>"
  data-token="apx_pub_<your-token>"
  data-api-base="https://<portal-host>"
  data-welcome-message="Hi! How can I help you today?"
  data-theme="light"
  data-position="bottom-right"
  async
></script>
```

### Configuration attributes

| Attribute | Required | Default | Description |
|-----------|----------|---------|-------------|
| `data-agent-id` | Yes | — | UUID of the agent to chat with |
| `data-token` | Yes | — | `apx_pub_...` token from the portal |
| `data-api-base` | Yes | — | Base URL of your Apex API (e.g. `https://api.yoursite.com`) |
| `data-welcome-message` | No | `"Hi! How can I help you today?"` | First message shown when the panel opens |
| `data-theme` | No | `light` | `light` or `dark` |
| `data-position` | No | `bottom-right` | `bottom-right` or `bottom-left` |

### How it works

- The widget mounts inside a **Shadow DOM** — its CSS cannot leak into your page and your page's CSS cannot affect it.
- On first send the widget calls `POST /api/v1/public/chat` with `Authorization: Bearer <token>`. The server returns a `session_id` and `conversation_id`. All subsequent turns send `X-Apex-Session: <session_id>` to maintain continuity for the page session.
- `conversation_id` is kept in memory (and optionally `sessionStorage`) — refreshing the page starts a new conversation.
- A `401` (bad/revoked token) or `403` (origin not allowed) is surfaced as a friendly inline error so the operator sees it immediately.

### CDN upgrade path

Serving `widget.js` from the portal is sufficient for self-hosted installs. When you're ready to move to a CDN (lower latency, versioning, cache control):

1. Upload `portal/public/widget.js` to your CDN (e.g. `https://cdn.yoursite.com/widget/v1/widget.js`).
2. Update the `src=` URL in the embedded script tags on customer pages.
3. The widget code itself needs no changes — the bundle has no hardcoded URLs.

---

## Token hygiene

- **One token per external product / environment.** Never share a token across products; revoke and re-issue independently.
- **Set `allowed_origins`** to the exact origin(s) of the embedding product. Leave empty only in local dev.
- **Rotate tokens** if an environment is decommissioned or a contractor leaves. Revocation is instant.
- **Do not log plaintext tokens.** The portal shows the token exactly once at creation time; after that only the prefix is visible.
- **Rate limit per workload.** The default of 20 req/min is intentionally conservative. Increase per token as needed; the limit is enforced independently per token, not globally per agent.

---

## Cloud / SaaS note

In a managed SaaS deployment the public runtime would typically sit behind an API gateway (AWS API Gateway, Kong, Apigee) that handles TLS termination, WAF rules, and DDoS protection. The Apex-level rate limit (`check_public_token_rate_limit`) is an inner defense; do not rely on it as the only layer in production.

The `CONVERSATION_STATE_TTL_SECONDS` env var (default 86400 s / 1 day) controls how long an external session's conversation history survives in Postgres (rows older than the TTL count as missing; an hourly job deletes them). Tune this per product SLA.
