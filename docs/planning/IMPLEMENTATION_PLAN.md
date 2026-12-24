# Apex — Implementation Plan v2

This is the master plan to take Apex from its current state to a commercially viable open-core product.

**Current state:** Core platform complete — agents, RAG, tools, evaluation (full loop including weak spots), monitoring, consumer experience. Ready to harden and commercialize.

**Goal:** Open-core product with a free community edition on GitHub and a paid enterprise tier generating recurring revenue, with a cloud SaaS option.

---

## Phase overview

| Phase | Goal | Detail |
|-------|------|--------|
| **0** | Open source readiness | [PHASE_0_OSS_READINESS.md](phases/PHASE_0_OSS_READINESS.md) |
| **1** | Product quality & hardening | [PHASE_1_PRODUCT_QUALITY.md](phases/PHASE_1_PRODUCT_QUALITY.md) |
| **1.5** | Runtime exposure & agent sessions | [PHASE_1_5_RUNTIME_EXPOSURE.md](phases/PHASE_1_5_RUNTIME_EXPOSURE.md) |
| **2** | Integration layer (builds on 1.5) | [PHASE_2_INTEGRATIONS.md](phases/PHASE_2_INTEGRATIONS.md) |
| **3** | Enterprise tier | [PHASE_3_ENTERPRISE.md](phases/PHASE_3_ENTERPRISE.md) |
| **4** | Cloud SaaS | [PHASE_4_CLOUD_SAAS.md](phases/PHASE_4_CLOUD_SAAS.md) |
| **5** | Go-to-market & distribution | (not published) |

---

## What's already done

| Area | Status |
|------|--------|
| Agent builder (CRUD, tools, knowledge base, model refs) | ✅ |
| Knowledge base + RAG pipeline + pgvector | ✅ |
| Chat API + conversation state (Redis) | ✅ |
| Consumer experience (end_user role, invite flow, consumer chat) | ✅ |
| Evaluation — runs, scoring, batch, trends, test suites, regression, weak spots | ✅ |
| Monitoring — token usage, latency, tool stats, error rates | ✅ |
| Self-querying RAG (Phase 1.1) | ✅ |
| Guardrails — provider registry, per-agent config (Phase 1.2) | ✅ |
| Multi-tenancy (org + members + roles) | ✅ |
| Docker Compose dev stack | ✅ |

---

## Dependency map

```
Phase 0 (OSS readiness)
  └── must complete before going public
  └── org isolation audit is a correctness fix, not a nice-to-have

Phase 1 (product quality)
  └── 1.2 basic guardrails → feeds into Phase 3 enterprise guardrails
  └── 1.3 hardening → required before Phase 4 cloud
  └── 1.4 background triggers → standalone, any time

Phase 1.5 (runtime exposure & agent sessions)
  └── public runtime plane + per-agent tokens + agent-session identity
  └── REQUIRED before Phase 2.3 (widget) and 2.4 (Slack) — they build on its auth
  └── enables external/non-employee users + one org running many agents in many products

Phase 2 (integration layer) — builds on Phase 1.5
  └── 2.1 webhooks → feeds Phase 3 quota alerts + audit event delivery (independent of 1.5)
  └── 2.2 API keys → control-plane machine auth; required before Phase 3
  └── 2.3 web widget → bundle/UI only; auth + endpoint come from Phase 1.5
  └── 2.4 Slack → maps Slack users to Phase 1.5 agent sessions, not org members

Phase 3 (enterprise tier)
  └── 3.1 SSO → first thing enterprise security teams ask for
  └── 3.2 audit logs → first thing enterprise compliance teams ask for
  └── 3.5 quotas → required for cloud SaaS billing metering

Phase 4 (cloud SaaS)
  └── requires Phase 1.3 hardening
  └── requires Phase 3 to be commercially viable
  └── requires Phase 2.1 webhooks + 2.2 API keys

Phase 5 (GTM)
  └── GitHub launch requires Phase 0 complete
  └── first 10 customers requires Phase 1 complete
  └── enterprise sales requires Phase 3.1 + 3.2
```

---

## Recommended execution order

For a solo or small team, this is the most value-per-week ordering:

```
Week 1–2   Phase 0        OSS readiness — unblocks everything
Week 3–5   Phase 1.3      Production hardening — auth, rate limiting, health checks
Week 4–5   Phase 1.2      Basic guardrails — differentiator + enterprise prerequisite
Week 6     Phase 5.1      GitHub launch — go public
Week 7–8   Phase 2.1      Webhooks — makes Apex composable, drives integration adoption
Week 8–9   Phase 2.2      API keys — programmatic access, unlocks enterprise use cases
Week 9–11  Phase 1.5      Runtime exposure & agent sessions — external/customer-facing use, multi-product
Week 11–12 Phase 2.3+2.4  Web widget + Slack — thin connectors on the 1.5 foundation
Week 12–15 Phase 3.1+3.2  SSO + audit logs — first enterprise sales blockers
Week 15+   Phase 3.3–3.8  Deepen enterprise tier based on customer feedback
Month 5+   Phase 4        Cloud SaaS — when customer volume justifies ops overhead
```

**Time to launch-ready (Phase 0 + 1.2 + 1.3):** ~5 weeks
**Time to first enterprise sale (Phase 0 + 1 + 2.1 + 2.2 + 3.1 + 3.2):** ~3–4 months
