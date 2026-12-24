# E1: Knowledge routes + confirmed bugs

Factory: epic `apex-rebuild` · feature `e1-knowledge-routes` (branch `feature/e1-knowledge-routes`)

## Goal

`apex/src/apex/api/v1/routes/knowledge.py` (911 lines, 13 endpoints) becomes a thin
route module: each endpoint validates input, calls one service method and returns a
response. The bugs found while reviewing it (2026-12-24) are fixed with regression
tests. This epic is also the reference pattern for thinning `evaluation.py` (1049
lines), `auth.py` (833) and `agents.py` (630) later.

## Verified facts (2026-12-24)

- `BaseRepository.update(self, id, **kwargs)` (`apex/src/apex/repositories/base.py:71`)
  takes keyword arguments, but three callers pass a dict positionally:
  - `apex/src/apex/services/knowledge_service.py:139` → `PUT /api/v1/knowledge/knowledge-bases/{id}`
    returns **500 `TypeError`** (reproduced against the running API).
  - `apex/src/apex/api/v1/routes/knowledge.py:859` → `PUT /knowledge/knowledge-bases/{kb_id}/tools/{tool_id}`.
  - `apex/src/apex/services/tool_service.py:164` → `PUT /api/v1/tools/{id}`.
  The portal calls all three (`portal/src/lib/api/knowledge.ts`, tools API).
- The "KB belongs to caller's org" check is copy-pasted ~11 times in `knowledge.py`.
- `KnowledgeService(...)` is built by hand 6 times; `KnowledgeBaseResponse` mapping
  repeated 4 times; `ToolResponse` mapping 2 times.
- Routes call repositories directly (list KBs, list documents, list/update/delete KB tools).
- `search_documents` embeds the query and searches the vector store inside the route.
- File validation (MIME allowlist, size limit, filename sanitizing) and parsing live in
  the route; the upload flow (chunk → persist → commit → background embed → audit) is
  duplicated between `upload_documents` and `upload_files`.
- `get_vector_store` / `get_embedding_service` are duplicated in `routes/chat.py` and
  `routes/evaluation.py` (as `_get_embedding_service`).
- Bulk delete does one `get` per id, then one delete per id, and writes no audit log.
  KB tool update/delete write no audit log either.
- The upload-files 500 path returns `str(e)` to the client.
- No knowledge endpoint uses `require_permission` (`apex/src/apex/api/dependencies.py:194`),
  though `knowledge:*` permissions exist (see `tests/unit/api/test_require_permission.py`).
- `tests/integration/api/test_org_isolation.py::test_knowledge_base_isolation` called
  `/api/v1/knowledge` and `/api/v1/knowledge/{id}`; the real paths are
  `/api/v1/knowledge/knowledge-bases[/{id}]`, so the test could not pass.

**Already fixed by E0B (PR #25):** the three `update(id, dict)` calls now pass
`**data` and handle a `None` result (found by mypy in E0B-T4), and the isolation test
uses the right URLs and covers get + delete (E0B-T2). Neither has a regression test for
the `update` calls, and the isolation test does not cover update, documents, search or
upload. T1 and T2 below cover only what is left.

## Tasks

### T1: Regression tests for the BaseRepository.update fixes
Outcome: pull-request
Depends on: none
Scope:
- E0B already changed the three call sites (`knowledge_service.py` KB update,
  `routes/knowledge.py` KB tool update, `tool_service.py` `update_tool`) to
  `update(id, **data)`. Add unit tests (fake repository or `AsyncMock`) proving each
  path passes keyword arguments and handles `update()` returning `None`: KB rename,
  KB tool update, `ToolService.update_tool`.
- Grep `apex/src` for any remaining `.update(<id>, <dict>)` positional call and fix it.
Done when:
- The new unit tests fail if a call site goes back to passing a dict positionally,
  and pass now.

### T2: Extend the knowledge-base org isolation test
Outcome: pull-request
Depends on: none
Scope:
- `test_knowledge_base_isolation` already uses the right URLs and covers get and
  delete. Extend it: org B also gets 404 on update (`PUT`), list documents, search and
  upload for org A's KB.
Done when:
- The test exercises those endpoints and passes in the CI integration job.

### T3: Shared knowledge dependencies
Outcome: pull-request
Depends on: T1
Scope:
- Move `get_vector_store` and `get_embedding_service` into one shared module
  (e.g. `apex/src/apex/api/providers.py`) and use it from `knowledge.py`, `chat.py`
  and `evaluation.py`; delete the duplicates.
- Add `get_knowledge_service` and `get_owned_knowledge_base` (404 unless the KB
  belongs to the principal's org) dependencies, exposed as
  `KnowledgeServiceDep = Annotated[KnowledgeService, Depends(...)]` and
  `OwnedKnowledgeBase = Annotated[KnowledgeBase, Depends(...)]`.
- Replace every hand-built service and copy-pasted ownership check in `knowledge.py`.
- Response mapping: pure functions or `model_validate` on the response schemas
  (handle `meta_data` → `metadata` and datetime → ISO string once).
Done when:
- No `KnowledgeService(` constructor and no inline org check remains in `knowledge.py`.
- Unit test for `get_owned_knowledge_base` (own KB returns it; other org's KB and
  missing KB raise 404).
- All endpoints keep the same paths, status codes and response shapes.

### T4: Move logic from knowledge routes into the service
Outcome: pull-request
Depends on: T3
Scope:
- New service methods: `search(kb_id, query, k)`, `list_knowledge_bases(org_id)`,
  `list_documents(kb_id)`, `delete_documents(kb_id, ids)` (one query to verify
  ownership, one bulk vector delete, one bulk DB delete), and KB-tool
  list/update/delete (or delegate to `ToolService`).
- Upload pipeline: one shared service method used by both upload endpoints.
- File handling as pure functions in a module such as
  `apex/src/apex/services/uploads.py`: `sanitize_filename`, `validate_upload`
  (MIME + size), returning values or raising domain errors.
- Domain errors (`NotFoundError`, `ValidationError`, `UnsupportedMediaError`,
  `PayloadTooLargeError`) mapped to HTTP status codes by one exception handler
  registered in `main.py`, so routes stop building `HTTPException` by hand.
- The 500 path never returns `str(e)`; log it, return a generic message.
Done when:
- `knowledge.py` contains no repository imports and no business logic; target
  under ~300 lines.
- Unit tests for the pure upload functions and for `delete_documents` query count.
- Endpoint contracts unchanged (same paths, codes, shapes).

### T5: Audit and permissions on knowledge endpoints
Outcome: pull-request
Depends on: T4
Scope:
- Audit-log bulk delete (one entry with the ids) and KB tool update/delete, using
  existing `Action` values or new ones in `apex/src/apex/core/audit_actions.py`.
- Apply `require_permission` to knowledge endpoints: `knowledge:view` for reads,
  `knowledge:edit`/`knowledge:delete` (or the names the roles system already defines;
  check `role_service.py` and the role seed data) for writes. Match how other
  routes (e.g. `agents.py`) enforce permissions.
Done when:
- A member without the write permission gets 403 on create/update/delete/upload.
- Tests cover one read and one write permission check.
