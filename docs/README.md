# Apex Documentation Map

Start here. This tells you **where to look for what** — for both humans and AI
agents. Each kind of knowledge has exactly one home, so nothing drifts.

## Retrieval guide — "I need to know…"

| I need to know… | Read | Time horizon |
|-----------------|------|--------------|
| **What's done / current status** | [`PROJECT_STATE.md`](PROJECT_STATE.md) | present |
| **A non-obvious fact / gotcha / key path** | [`PROJECT_STATE.md`](PROJECT_STATE.md) → "Facts worth caching" | present |
| **Why a change was made** | [`DECISIONS.md`](DECISIONS.md) | past |
| **What we're building next / the plan** | [`planning/quality-loop/`](planning/quality-loop/README.md) — **the current plan of record** (positioning + quality loop) | future |
| **Architecture, layers, coding rules, nav** | [`/CLAUDE.md`](../CLAUDE.md) | stable |
| **How to run / install the product** | [`/README.md`](../README.md) | stable |

## The sources of truth (no overlap)

1. **`/CLAUDE.md`** — *stable* architecture, layer rules, code navigation. Changes
   rarely. The "how the system is built" reference.
2. **`docs/PROJECT_STATE.md`** — *the present.* The single source of truth for
   status ("what's done") and cached facts. Update it in the same commit a feature
   ships or a stable fact is discovered.
3. **`docs/DECISIONS.md`** — *the past.* Append-only log of **why**. Git shows what
   changed; this shows the intent and the rejected alternative. Enforced by the
   `commit-msg` hook (see below).
4. **`docs/planning/`** — *the future.*
   ⚠️ **[`planning/quality-loop/`](planning/quality-loop/README.md) is the plan of record**
   (positioning, CI for agents, improve loop, packs, one-command install);
   [`planning/rebuild/`](planning/rebuild/README.md) is the finished plan before it. The
   older roadmap, implementation plan and numbered docs in `planning/phases/` describe
   earlier directions — read them as history, **do not continue that sequence.**
   `archive/` holds superseded plans.

## Process for AI agents

**On retrieval / reasoning — read in this order, stop when answered:**
1. `PROJECT_STATE.md` — is the answer a current fact or status? Usually yes.
2. `DECISIONS.md` — does the question start with "why"? Look here.
3. `CLAUDE.md` — architecture / where-does-code-live.
4. The code itself — only when the above don't answer it.

**On making a change — write knowledge back:**
- Touching `apex/` or `portal/`? Add a `DECISIONS.md` entry
  (what + why + alternative rejected) **in the same commit** — the `commit-msg`
  hook blocks the commit otherwise. Trivial change? Put `[skip-log]` in the message.
- Shipped a feature or learned a durable fact? Update `PROJECT_STATE.md`.
- New contributor? Run `./scripts/setup-hooks.sh` once to install the hook.

## Not documentation

- `examples/sample-knowledge-base/` — sample policy docs for RAG demos/tests.
- `dev/` — gitignored local scratch (personal TODOs, setup notes); not shared truth.
