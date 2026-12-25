> Historical: Conduit was replaced by the Apex AgentRuntime (LangGraph) in E3, see docs/planning/rebuild/E3_AGENT_RUNTIME.md.

# Phase 2.5 — Implementation Plan (MCP — Model Context Protocol)

**Spec:** `docs/planning/phases/PHASE_2_INTEGRATIONS.md §2.5`  
**Status:** **Deferred — do not start before Phase 3.**  
**Prerequisite reading:** `docs/PROJECT_STATE.md`, `CLAUDE.md`, the tool registry
(`apex/src/apex/models/tool.py`, `apex/src/apex/services/tool_service.py`,
`apex/src/apex/services/api_tool_service.py`, `rag_tool_service.py`), and conduit's
tool-calling layer (`conduit/src/conduit/`).

> **This is a forward-looking plan, intentionally lighter than 2.2–2.4.** The spec
> defers MCP until after Phase 3, "once MCP adoption in enterprise tooling is
> clearer." It is not on the critical path. This document records *how* we'd build it
> and *what to verify first*, so the work is shovel-ready when prioritized — not a
> checklist to execute now.

---

## Why later (keep this honest)

- Nothing depends on it. The integration flywheel is already served by webhooks
  (2.1), API keys (2.2), the widget (2.3), and Slack (2.4).
- MCP the spec is still moving; building against it early risks rework.
- The value is *positioning* ("infrastructure-compatible, not a walled garden"),
  which matters most once there's an enterprise story (Phase 3) to position.

**Revisit trigger:** after Phase 3 ships, or sooner if a concrete customer/partner
asks to drive Apex tools from Claude Desktop / Cursor, or to let Apex agents consume
an external MCP server. Until then this stays a one-pager.

---

## Two independent directions (build either, not necessarily both)

MCP is bidirectional. Treat these as **separate, independently-shippable** features
and sequence by demand:

### Direction 1 — Apex *as* an MCP server (export Apex tools)
Expose an agent's tools so any MCP client (Claude Desktop, Cursor, …) can invoke them.

- `GET /api/v1/agents/{id}/mcp` (or `/api/v1/public/agents/{id}/mcp` for external
  clients) returns the **MCP server manifest** describing that agent's tools —
  names, descriptions, and JSON Schemas derived from the existing tool definitions.
- An MCP transport endpoint executes a tool call from a client and returns the result.
- **Auth:** reuse the Phase 1.5 per-agent `AgentPublicToken` for external clients (it
  already exists, is origin/rate/cost-bound, and is the right granularity), or an org
  API key (2.2) for control-plane/internal clients. **Do not invent new auth.**
- **Reuse, don't rebuild:** the tool registry already holds input schemas
  (`Tool.input_schema` / api-tool + rag-tool services). The manifest is a *projection*
  of existing tool metadata into MCP's manifest shape — a serializer, not a new model.

### Direction 2 — Apex agents *consume* external MCP servers (import tools)
Let an agent add an external MCP server URL as a tool source.

- Extend the tool registry with a new tool source type `mcp` alongside the existing
  api/rag tool types (`Tool` model + `tool_service`).
- A new `mcp_tool_service.py`: on agent load, fetch the remote MCP manifest, register
  each remote tool as a conduit `Tool` whose `fn` proxies the call to the remote MCP
  server over the MCP transport.
- This plugs into conduit's existing `make_agent(model, tools=[...])` path — conduit
  already abstracts tool calling, so the integration point is "produce conduit `Tool`
  objects from a remote manifest."
- **Security:** outbound calls to third-party MCP servers need the same guardrails as
  the existing api-tool calls (timeouts, allowlist, secret handling via `encrypt_secret`).

---

## Verify-first checklist (do this when the work is greenlit, before designing in detail)

- [ ] Pin the **MCP spec version** to target and check whether a maintained Python MCP
      SDK exists; prefer it over hand-rolling the transport (`poetry add` it).
- [ ] Decide transport: stdio (local clients like Claude Desktop) vs. HTTP/SSE (remote).
      Apex is a server → HTTP/SSE is the likely fit for Direction 1; confirm against the
      then-current spec.
- [ ] Confirm conduit's tool abstraction can wrap a remote async tool call cleanly
      (Direction 2) — it already supports `Tool(name, fn, input_schema)`, so this should
      be a thin adapter; verify no blocking-I/O assumptions.
- [ ] Map MCP tool-schema format ↔ the existing `Tool.input_schema` (Pydantic/JSON
      Schema) — confirm a lossless projection both ways.
- [ ] Decide auth surface per direction (public token vs. org API key) and document it.

---

## Rough scope (for when it's prioritized)

| Area | Direction 1 (export) | Direction 2 (import) |
|------|----------------------|----------------------|
| Models | none (projection of `Tool`) | add `mcp` tool source type to `Tool` |
| Services | `mcp_export_service.py` — manifest + tool exec | `mcp_tool_service.py` — fetch manifest, proxy calls |
| Routes | `GET /agents/{id}/mcp` + MCP transport endpoint | (config only — add MCP URL to agent's tools) |
| conduit | — | adapter: remote MCP tool → conduit `Tool` |
| Auth | `AgentPublicToken` / org API key (reuse) | outbound secret via `encrypt_secret` |
| Portal | "MCP" panel on agent — show server URL + connected clients | tool registry: "Add MCP server" source |
| Tests | manifest shape; tool exec via a mock MCP client | manifest fetch + proxied call to a mock MCP server |

---

## Completion criteria (when eventually built)

- [ ] (Dir 1) An MCP client (e.g. Claude Desktop) can discover and invoke an Apex
      agent's tools using a per-agent token.
- [ ] (Dir 2) An Apex agent can add an external MCP server URL and call its tools
      within a normal chat turn, with the same guardrails as api-tools.
- [ ] Auth reuses Phase 1.5 tokens / 2.2 API keys — no new credential type.
- [ ] `docs/PROJECT_STATE.md` Phase 2.5 row → ✅; `docs/DECISIONS.md` entry
      (MCP SDK choice, transport choice, which direction(s) shipped and why).

---

## Files likely touched — quick reference (indicative, not binding)

| File | Action |
|------|--------|
| `apex/src/apex/models/tool.py` | (Dir 2) Add `mcp` tool source type |
| `apex/src/apex/services/mcp_export_service.py` | (Dir 1) New — manifest + tool exec |
| `apex/src/apex/services/mcp_tool_service.py` | (Dir 2) New — remote manifest fetch + proxy |
| `apex/src/apex/api/v1/routes/agents.py` (or new `mcp.py`) | (Dir 1) `GET /agents/{id}/mcp` + transport |
| `conduit/src/conduit/` | (Dir 2) Adapter: remote MCP tool → conduit `Tool` |
| `apex/pyproject.toml` | Add MCP SDK dependency |
| `portal/src/app/(dashboard)/agents/[id]/edit/page.tsx` | MCP panel / tool source |
| `docs/PROJECT_STATE.md`, `docs/DECISIONS.md` | Status + decision when shipped |

**Do not begin implementation until this phase is explicitly prioritized post-Phase 3.**
</content>
