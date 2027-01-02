# API Overview

All routes are prefixed `/api/v1`. Full interactive docs at `/docs` (Swagger) and `/redoc`.

## Authentication

All routes except `/auth/register` and `/auth/login` require a Bearer token.

```bash
# Register
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"secret","organization_name":"Acme"}'
# → {"access_token":"<jwt>","token_type":"bearer"}

# Login
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"secret"}'
```

Set `TOKEN` for the examples below:
```bash
TOKEN="<access_token from register/login>"
```

---

## Agents

```bash
# Create an agent (requires a model_ref_id from /model-refs)
curl -X POST http://localhost:8000/api/v1/agents \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Support Bot","model_ref_id":"<uuid>","system_message":"You are a helpful assistant."}'

# List agents
curl http://localhost:8000/api/v1/agents \
  -H "Authorization: Bearer $TOKEN"

# Chat with an agent
curl -X POST http://localhost:8000/api/v1/agents/<agent_id>/chat \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"message":"Hello","conversation_id":"<uuid or omit for new>"}'
```

Replay runs (`target` other than `saved`) need the suite to have an agent. The run records `target` and, for `version:N`, `agent_version_number`; each score carries `replayed_messages`. Replay never calls write API tools (POST, PUT, PATCH, DELETE return "not called during replay"), fires no webhooks, counts against the org quota and appears in monitoring only with `include_replay=true`.

Versions and drafts (always on):

- `GET /agents/{id}/versions`, `GET /agents/{id}/versions/{n}`, `POST /agents/{id}/versions/{n}/restore`.
- `PUT /agents/{id}/draft` stores a draft config (same shape as a version snapshot: `system_message`, `model_ref_id`, `tool_ids`, `knowledge_base_ids`, `guardrail_config`, `pii_config`, `max_iterations`, `temperature`, `max_tokens`, `config`). Only `model_ref_id` is required; keys you leave out are filled from the live agent, so a draft is always a full config. Ids must belong to the org (422 otherwise). The live agent is not changed.
- `GET /agents/{id}/draft` returns it (404 if none); `DELETE /agents/{id}/draft` discards it (204).
- `POST /agents/{id}/draft/ship` (body `{note?}`) applies the draft to the agent, clears it, and records two versions: "before shipping draft" (the old config) and the shipped config carrying your note. Returns the updated agent.

Manifest (`apex.yaml`, schema `docs/manifest.schema.json`, version `1`):

- `POST /manifest/apply` body `{manifest, mode}` (`manifest` is the parsed `apex.yaml` as JSON; `mode` is `draft` (default), `ship` or `create`). Model, tool and knowledge base names are resolved in the org; unknown names give 422 listing all of them (tools are never created). The agent is matched by `agent.name`: `create` fails (422) if it exists, `draft` and `ship` create it live when it does not exist yet. For an existing agent `draft` writes the draft and `ship` writes it and ships it (note "applied manifest"). Only the keys the manifest sets are written, the rest comes from the live config (same path as `PUT /agents/{id}/draft`): an omitted `tools`, `knowledge` or `guardrails` keeps the current value, `tools: []` detaches all. A new agent without `agent.model` takes the model of the org's default agent.
- `judge` is upserted by name (its model is the agent's model; an existing judge keeps its model). `suites` are upserted by name for this agent: each case becomes a saved conversation holding the user turns (plus the `reference` answer, flagged), and the suite's conversation list is replaced by the manifest's cases.
- `GET /agents/{id}/manifest` exports the live config (`?draft=true`: the draft) and the agent's suites; `?judge=<name>` adds that judge config.
- Response of apply: `{agent_id, mode, created, draft, shipped, judge_config_id, suite_ids}`.

---

## Knowledge bases

```bash
# Create a knowledge base
curl -X POST http://localhost:8000/api/v1/knowledge \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Product Docs"}'

# Upload a document
curl -X POST http://localhost:8000/api/v1/knowledge/<kb_id>/documents \
  -H "Authorization: Bearer $TOKEN" \
  -F "file=@/path/to/doc.pdf"

# Semantic search
curl -X POST http://localhost:8000/api/v1/knowledge/<kb_id>/search \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"query":"how do I reset my password","k":5}'
```

---

## Connections and model refs

```bash
# Create a connection (stores the env var name, not the key itself)
curl -X POST http://localhost:8000/api/v1/connections \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"OpenAI","provider":"openai","api_key_env_var":"OPENAI_API_KEY"}'

# Create a connection with a stored key (needs APEX_ENCRYPTION_KEY on the server, permission connections:manage)
curl -X POST http://localhost:8000/api/v1/connections \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"OpenAI","connection_type":"vendor_api","provider":"openai","auth_type":"stored","api_key":"<provider key>"}'

# Check settings before saving / a saved connection; list the provider's models
curl -X POST http://localhost:8000/api/v1/connections/test -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" -d '{"provider":"openai","api_key":"<provider key>"}'
curl -X POST http://localhost:8000/api/v1/connections/<id>/test -H "Authorization: Bearer $TOKEN"
curl http://localhost:8000/api/v1/connections/<id>/models -H "Authorization: Bearer $TOKEN"

# Create a model ref (links a connection to a specific model)
curl -X POST http://localhost:8000/api/v1/model-refs \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"GPT-4o","connection_id":"<uuid>","model_name":"gpt-4o"}'
```

Stored keys:

- `api_key` is write-only on `POST`/`PUT /connections` (use with `auth_type: "stored"`; sending it on `PUT` replaces the key). Responses never contain the key or ciphertext, only `auth_type`, `api_key_last4`, `key_updated_at`, `key_updated_by`, `last_used_at`, `key_status` (`ok` | `rejected` | `unknown`). The same shape appears in `model-refs[].connection`.
- Without `APEX_ENCRYPTION_KEY` on the server, saving a key returns 400 ("Set APEX_ENCRYPTION_KEY on the server to store API keys").
- `POST /connections/test` (body: `provider`, `connection_type?`, `base_url?`, `api_key?` or `api_key_env_var?`, `api_version?`) and `POST /connections/{id}/test` return `{ok, model_count, error}`; `error` is plain language (invalid key / cannot reach URL / other) and never includes the key or the provider response.
- `GET /connections/{id}/models` returns `[{id, name?}]` (cached 10 minutes per connection); 502 with a plain message when the provider fails. Model ids remain free text.
- Permissions: `connections:manage` (create, update, delete, test) — org_admin/owner/super_admin; `connections:view` (list, get, models) — also agent_builder, content_manager, analyst.
- `DELETE /connections/{id}` returns 409 naming the agents that use it unless `?force=true`.
- A provider 401/403 during chat or evaluation sets `key_status=rejected` and returns 502 "The API key for connection X was rejected by the provider".

---

## Evaluation

```bash
# Create a judge config
curl -X POST http://localhost:8000/api/v1/evaluation/judge-configs \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Default","prompt_template":"Rate this response 1-5: {{agent_response}}","model_ref_id":"<uuid>"}'

# Run evaluation on a saved conversation
curl -X POST http://localhost:8000/api/v1/evaluation/runs \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"Run 1","scope_type":"single","scope_payload":{"saved_conversation_id":"<uuid>"},"judge_config_id":"<uuid>"}'

# Run a test suite. target: live (default) | draft | version:N asks the agent again with that
# config and judges the new answers; saved re-judges the saved answers without asking
curl -X POST http://localhost:8000/api/v1/evaluation/test-suites/<suite_id>/run \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"judge_config_id":"<uuid>","target":"draft"}'

# Get score trends
curl "http://localhost:8000/api/v1/evaluation/trends?days=30" \
  -H "Authorization: Bearer $TOKEN"
```

---

## Monitoring

```bash
curl http://localhost:8000/api/v1/monitoring/summary \
  -H "Authorization: Bearer $TOKEN"

curl http://localhost:8000/api/v1/monitoring/usage \
  -H "Authorization: Bearer $TOKEN"
```

## Optional features

`GET /api/v1/meta/features` (public) returns the enabled `APEX_FEATURES` set. Routes of `schedules`, `webhooks`, `sso`, `custom_roles` (off by default) and `retention` (on by default) answer `404` while their switch is off.
