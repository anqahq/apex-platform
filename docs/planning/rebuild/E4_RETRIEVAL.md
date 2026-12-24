# E4: Retrieval quality

Factory: epic `apex-rebuild` · feature `e4-retrieval` (branch `feature/e4-retrieval`)

## Goal

Retrieval is measurably better and costs nothing to run: embeddings come from a
self-hosted embedding service, search is hybrid (full-text + vector), and the
knowledge tool returns passages with sources instead of making its own LLM call.
Every change is accepted on numbers from a labeled retrieval eval set.

## Facts (2026-12-24)

- `apex/src/apex/ml/rag/embeddings.py::EmbeddingService` runs
  `all-MiniLM-L6-v2` in-process via sentence-transformers
  (`ml/rag/huggingface_provider.py`), preloaded into `app.state` and also loaded
  by `schedule_worker.py`. Model input limit is 256 tokens: longer chunks are
  silently truncated. Default `chunk_size` is 1000 characters, max allowed 5000.
- `settings.embedding_model = "all-MiniLM-L6-v2"`, `settings.embedding_dimension = 384`
  (`apex/src/apex/core/config.py:62,102`).
- Vectors live in table `vector_embeddings` (`apex/src/apex/storage/pgvector_store.py`),
  searched by cosine distance `<=>`. No full-text search, no reranker.
- `apex/src/apex/services/rag_tool_service.py` builds a tool whose function retrieves
  passages and then calls an LLM with a RAG template; the main agent receives that
  generated answer, not the passages.
- Embedding at upload runs as a FastAPI `BackgroundTasks` task
  (`services/document_ingestion_tasks.py::finalize_document_embeddings_task`).

## Tasks

### T1: Labeled retrieval eval set and recall@k harness
Outcome: pull-request
Depends on: none
Scope:
- `apex/evals/retrieval/`: a small synthetic corpus (10–20 short documents with
  exact terms such as product codes, names, policy numbers, plus paraphrased
  content) and 40–60 labeled questions, each with the id(s) of the supporting chunk.
- A script/pytest marker that ingests the corpus into a fresh KB and reports
  recall@1, recall@5 and MRR as JSON; runnable locally and in CI.
Done when:
- `poetry run python -m apex.evals.retrieval` (or equivalent) prints metrics for the
  current retrieval and the baseline numbers are committed in
  `apex/evals/retrieval/BASELINE.md`.

### T2: OpenAI-compatible embedding client
Outcome: pull-request
Depends on: none
Scope:
- `EmbeddingService` gains a backend that calls `POST {EMBEDDING_BASE_URL}/embeddings`
  (OpenAI request/response shape) with batching, timeout and retry; settings
  `EMBEDDING_PROVIDER=local|openai_compatible`, `EMBEDDING_BASE_URL`,
  `EMBEDDING_API_KEY` (optional), `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION`.
- Validate on startup that the returned vector length equals `EMBEDDING_DIMENSION`.
- Keep the in-process backend as `local` for now.
Done when:
- Unit tests with an `httpx` mock transport cover batching, dimension mismatch
  error and retry.

### T3: Embedding service container (free, self-hosted)
Outcome: pull-request
Depends on: T2
Scope:
- Add an `embeddings` service to `docker-compose.yml` running Hugging Face Text
  Embeddings Inference (CPU image) with `BAAI/bge-small-en-v1.5` (384 dims, so no
  vector migration), with a model cache volume and a health check. Check the
  current TEI image tag and that its OpenAI-compatible `/v1/embeddings` route exists;
  if not, use Ollama with an equivalent model and document why.
- Default `EMBEDDING_PROVIDER=openai_compatible` pointing at it; document switching
  to a hosted API in `.env.example`.
- bge models expect a query instruction prefix for queries; apply it in the client
  for query embeddings only, configurable.
- Re-embed command: a CLI/admin function that re-embeds all chunks of a KB.
Done when:
- `docker compose up` starts the service and ingestion + search work through it.
- T1 harness numbers recorded for bge-small vs the MiniLM baseline.

### T4: Hybrid search (full-text + vector, RRF)
Outcome: pull-request
Depends on: T1
Scope:
- Alembic migration: a generated `tsvector` column on chunk content with a GIN index
  (in `vector_embeddings` or the documents table, whichever holds searchable text).
- Repository method running full-text (`websearch_to_tsquery`) and vector queries,
  merged with reciprocal rank fusion (pure function, k=60 default) and scoped by
  knowledge base and organization.
- `search_mode=vector|hybrid` setting, default `hybrid` once numbers support it.
Done when:
- Unit tests for the RRF function; T1 harness shows hybrid vs vector numbers,
  recorded in `BASELINE.md`.

### T5: Optional reranker
Outcome: pull-request
Depends on: T4
Scope:
- Optional rerank step on the top-N fused results using a self-hosted cross-encoder
  (TEI rerank endpoint, e.g. `BAAI/bge-reranker-base`), off by default.
Done when:
- T1 harness numbers with and without reranking recorded; default chosen from them
  and the reason written in `DECISIONS.md`.

### T6: Retrieval-only knowledge tool
Outcome: pull-request
Depends on: T4, and E3-T2 (tools go through `AgentRuntime`)
Scope:
- The knowledge tool returns top passages with source metadata (document, chunk
  id, score) as structured tool output; no LLM call inside the tool.
- Keep the old generate-in-tool mode behind a per-tool config flag for comparison.
- Compare both modes on the same questions: answer accuracy (eval loop), latency
  and total tokens.
Done when:
- Comparison recorded in `DECISIONS.md`; default set from it.

### T7: Embed documents in the worker, not the API process
Outcome: pull-request
Depends on: T3, and E5-T2 (job queue)
Scope:
- Upload enqueues an `embed_documents` job instead of a `BackgroundTasks` task.
- Remove sentence-transformers from the API image if no `local` backend user remains.
Done when:
- API image no longer installs torch (or the reason it must is recorded).
