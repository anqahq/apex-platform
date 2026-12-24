# E3: Agent runtime → LangGraph

Factory: epic `apex-rebuild` · feature `e3-agent-runtime` (branch `feature/e3-agent-runtime`)

## Goal

All LLM and agent execution goes through one Apex-owned interface, `AgentRuntime`.
The first implementation wraps Conduit; the second uses **LangGraph** with
**`langchain-core` chat model integrations** (no legacy LangChain chains or agents).
Contract tests (E2) pass on both, then Conduit is deleted. Retry, timeout and correct
usage accounting are part of the interface, not afterthoughts.

## Facts (2026-12-24)

- 14 Apex files import Conduit: `services/chat_service.py`, `services/model_factory.py`,
  `services/rag_tool_service.py`, `services/api_tool_service.py`,
  `services/knowledge_service.py`, `ml/evaluation/judge.py`, `ml/rag/{embeddings,
  retriever, pipeline, query_parser, huggingface_provider}.py`,
  `storage/{vector_store, pgvector_store}.py`, `interceptors/llm_logging.py`.
- Imports used: `conduit.agent.make_agent`, `schema.messages`, `schema.options.ChatOptions`,
  `schema.responses`, `tools`, `core.protocols.ChatModel`, `providers.*`,
  `interceptors.context`, `errors`, `rag` (Document, RecursiveSplitter, stores).
- Agent loop: `conduit/src/conduit/agent/loop.py` — call model, run tool calls,
  repeat up to `max_iterations` (Agent column, default 10), else `MaxIterationsError`.
- Only `LLMMessageLoggingInterceptor` is used; **no retry and no timeout**
  (`chat_service.py:376`). Provider HTTP clients default to 60 s per call.
- Usage recorded from `result.response.usage` = **last call only**; earlier loop
  iterations and the RAG tool's nested generation are not counted.
- Providers in use: openai, anthropic, groq, azure_openai, openai_compatible, ollama.
- Agent settings: `system_message`, `temperature`, `max_tokens`, `max_iterations`.

## Tasks

### T1: Define the AgentRuntime contract
Outcome: pull-request
Depends on: none
Scope:
- New package `apex/src/apex/runtime/` with Apex-owned, Pydantic/dataclass types:
  `ChatMessage`, `ToolSpec` (name, description, JSON schema, async callable),
  `RunRequest` (model ref, messages, tools, system message, temperature,
  max_tokens, max_iterations, deadline), `RunResult` (final text, messages,
  tool calls, `Usage` aggregated over **all** calls, iterations), and a
  `AgentRuntime` protocol with `async run(request) -> RunResult`.
- Error types: `RuntimeTimeout`, `MaxIterationsExceeded`, `ProviderError`
  (retryable flag).
- No Conduit or LangChain imports in this package's contract module.
Done when:
- Types and protocol exist with docstrings on the public contract, plus unit tests
  for `Usage` aggregation (sum of calls, missing usage handled).

### T2: Conduit adapter behind AgentRuntime
Outcome: pull-request
Depends on: T1
Scope:
- `runtime/conduit_adapter.py` implementing `AgentRuntime` with Conduit: maps
  types, aggregates usage across every loop iteration (via an interceptor or
  callback), adds bounded retry with backoff on retryable provider errors (429,
  5xx, timeouts) and an overall request deadline.
- `ChatService` uses the runtime instead of `make_agent` directly.
Done when:
- E2 chat contract tests pass; new unit tests cover retry (fails twice then
  succeeds), deadline exceeded, and usage summed over a 2-call tool loop.

### T3: Move remaining Conduit uses behind Apex modules
Outcome: pull-request
Depends on: T2
Scope:
- Evaluation judge (`ml/evaluation/judge.py`) and RAG tool generation
  (`services/rag_tool_service.py`) call the runtime (single-call helper
  `runtime.complete(...)` if needed).
- RAG helpers that only use Conduit for data types or splitting
  (`Document`, `RecursiveSplitter`, store base classes) get Apex-owned equivalents
  in `apex/src/apex/rag/` (a small pure-function splitter is fine).
- `interceptors/llm_logging.py` becomes runtime-level logging.
Done when:
- `grep -r "conduit" apex/src` matches only `runtime/conduit_adapter.py`.
- Unit and E2 contract tests pass.

### T4: LangGraph adapter
Outcome: pull-request
Depends on: T3
Scope:
- Add `langgraph` and `langchain-core` plus provider packages
  (`langchain-openai`, `langchain-anthropic`, `langchain-groq`) to
  `apex/pyproject.toml`. Check current versions and APIs before writing code.
- `runtime/langgraph_adapter.py`: a tool-calling graph (model node → tools node →
  loop, capped by `max_iterations`), chat models built from Connection/ModelRef
  (OpenAI-compatible base URL covers ollama/openai_compatible; Azure via its
  integration), usage aggregated from every model call, same retry/deadline
  semantics as T2.
- Runtime selected by setting `AGENT_RUNTIME=conduit|langgraph` (default conduit).
Done when:
- E2 contract tests pass with `AGENT_RUNTIME=langgraph` (CI runs both, see T6).
- Unit tests for the graph with a fake chat model: plain answer, one tool call,
  max-iterations cap.

### T5: Switch default to LangGraph and delete Conduit
Outcome: pull-request
Depends on: T4
Scope:
- Default `AGENT_RUNTIME=langgraph`; remove the Conduit adapter, the
  `conduit-py` path dependency, `PYTHONPATH=/conduit/src` from `docker-compose.yml`
  and Dockerfiles, and the `conduit/` directory.
- Update `CLAUDE.md`, `docs/PROJECT_STATE.md`, `docs/architecture.md`.
Done when:
- No reference to Conduit remains outside git history and `DECISIONS.md`.
- Full test suite and Docker build pass.

### T6: CI matrix for both runtimes (operator)
Outcome: report
Depends on: T4
Scope:
- Report the workflow change that runs the contract tests once per
  `AGENT_RUNTIME` value until T5 lands.
Done when:
- The report contains a ready-to-paste workflow diff.
