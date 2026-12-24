# Phase 4 — Cloud SaaS

**Goal:** Run Apex as a managed service — customers sign up, pay monthly, and never touch infrastructure.
**Estimated effort:** 6–8 weeks
**Prerequisites:** Phase 1.3 (hardening), Phase 3 (enterprise tier), Phase 2.1 + 2.2 (webhooks + API keys)
**When to start:** When you have enough self-hosted customers to validate demand and justify the ops overhead.

---

## 4.1 Infrastructure

The current Docker Compose dev stack is not production-grade. Cloud SaaS needs managed services, horizontal scaling, and zero-downtime deploys.

### Compute

- [ ] Kubernetes manifests (or managed container service: Railway, Render, Fly.io for small scale; EKS/GKE for large)
- [ ] Separate deployments for: apex API, eval worker, schedule worker, portal, webhook delivery worker
- [ ] Horizontal pod autoscaling on apex API (scale on CPU/request rate)
- [ ] Resource limits on all pods

### Data

- [ ] Managed PostgreSQL with pgvector — options: Neon, Supabase, AWS RDS + pgvector extension, Tembo
- [ ] Managed Redis — Upstash (serverless, cheap for small scale) or ElastiCache
- [ ] S3-compatible object storage for documents (replace local filesystem):
  - Add `DOCUMENT_STORAGE_BACKEND=s3` to config
  - `DocumentStorageService` abstraction — local (dev) vs. S3 (production)
  - Presigned URLs for document download
  - Path isolation per org: `s3://bucket/{org_id}/documents/{doc_id}`

### Networking

- [ ] TLS termination at load balancer (not in app)
- [ ] Reverse proxy (nginx or cloud LB) in front of apex API and portal
- [ ] Expose the [Phase 1.5](PHASE_1_5_RUNTIME_EXPOSURE.md) public runtime plane (`/api/v1/public`) to the internet; keep the control plane internal — in the hosted tier Apex **is** the operator and runs the same control/runtime split as self-host
- [ ] `ALLOWED_ORIGINS` env var for CORS (don't use `*` in production)
- [ ] CDN for portal static assets (Cloudfront, Vercel, or Cloudflare Pages)

### CI/CD

- [ ] GitHub Actions: on push to `main` → run tests → build Docker image → push to registry (ECR/GHCR) → rolling deploy
- [ ] Separate staging environment (mirrors production, used for pre-release testing)
- [ ] Database migration as a pre-deploy job: `alembic upgrade head` runs before new pods start
- [ ] Rollback script: re-deploy previous image tag + run `alembic downgrade -1` if needed

---

## 4.2 Billing integration

**What:** Stripe subscriptions mapped to tiers. Usage metering for token-based charges.

### Plans

| Plan | Price | What's included |
|------|-------|----------------|
| Community | Free | Self-hosted only, no cloud |
| Cloud Starter | $X/mo | Cloud-hosted, community features, 1M tokens/month included |
| Cloud Pro | $Y/mo | All enterprise features, 10M tokens/month included |
| Cloud Enterprise | Custom | Negotiated, dedicated support, SLA |

### Tasks

- [ ] Stripe account + products + prices configured
- [ ] `OrgBilling` model — `org_id`, `stripe_customer_id`, `stripe_subscription_id`, `plan`, `status`
- [ ] **Checkout flow:**
  - `POST /billing/checkout` — create Stripe Checkout session, redirect to Stripe
  - Stripe webhook `checkout.session.completed` → provision org, set plan
- [ ] **Subscription management:**
  - `GET /billing/portal` — redirect to Stripe Customer Portal (upgrade, downgrade, cancel, update payment)
  - Stripe webhook `customer.subscription.updated` → update org plan
  - Stripe webhook `customer.subscription.deleted` → downgrade to free, send notice
- [ ] **Usage metering (token-based billing):**
  - At end of each month (or on a daily batch), report token usage to Stripe Meters
  - Use `stripe.billing.MeterEvent` for each org's token consumption above the plan's included amount
- [ ] **Plan enforcement middleware:**
  - Check `org.plan` before granting access to enterprise features (alongside the license key check for self-hosted)
  - Return informative upgrade prompt in API and portal when a feature is over-plan

**Key files:**
```
apex/src/apex/models/billing.py
apex/src/apex/services/billing_service.py
apex/src/apex/api/v1/routes/billing.py
portal/src/app/(dashboard)/settings/billing/
```

---

## 4.3 Multi-tenant isolation in cloud

The org isolation audit from Phase 0 covered the application layer. Cloud SaaS needs isolation at every layer.

- [ ] **DB:** all queries org-scoped (Phase 0 audit). Confirm with an automated test that runs all endpoints as two different orgs and checks no cross-org data leaks.
- [ ] **Redis:** all keys namespaced by `org_id` — `conv:{org_id}:{conv_id}`, `quota:{org_id}:...`. Audit all Redis key patterns.
- [ ] **Object storage:** per-org S3 path prefix (Phase 4.1). IAM policy prevents one org's credentials from accessing another's prefix.
- [ ] **Eval worker:** jobs are tagged with `org_id`. Worker processes them in isolation — no shared state between jobs.

---

## 4.4 Observability (internal ops)

**What:** Internal tooling so you know when something is broken before customers do.

- [ ] **Structured JSON logging** — every log line includes `org_id`, `user_id`, `request_id`, `duration_ms`
- [ ] **OpenTelemetry traces** on critical paths:
  - Chat request (breakdown: auth → guardrails → RAG retrieval → LLM call → output guardrails → response)
  - Eval worker job (breakdown: scope resolution → judge call → score persist)
- [ ] **Metrics (Prometheus or CloudWatch):**
  - Request rate, error rate, p50/p95/p99 latency per endpoint
  - Eval worker: queue depth, job duration, failure rate
  - Token usage per org (for billing reconciliation)
- [ ] **Alerting:**
  - PagerDuty or Slack alert on: error rate > 1% over 5 minutes, eval worker queue depth > 50, DB connection pool exhausted, p99 latency > 5s

---

## 4.5 Data residency (enterprise cloud)

**What:** Enterprise customers in regulated industries (finance, healthcare, EU) need guarantees that their data stays in a specific region.

- [ ] Multi-region deployment: at minimum US (us-east-1) and EU (eu-west-1)
- [ ] `OrgConfig.data_region` field — set at org creation, immutable
- [ ] Route API requests to the org's region (via edge routing or separate deployments per region)
- [ ] Ensure S3 bucket, RDS, and Redis are all in the same region as the org
- [ ] Document the data flow (what data goes where) for enterprise data processing agreements (DPAs)
