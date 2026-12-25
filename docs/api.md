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

# Create a model ref (links a connection to a specific model)
curl -X POST http://localhost:8000/api/v1/model-refs \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"name":"GPT-4o","connection_id":"<uuid>","model_name":"gpt-4o"}'
```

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

`GET /api/v1/meta/features` (public) returns the enabled `APEX_FEATURES` set. Routes of `schedules`, `webhooks`, `sso`, `custom_roles`, `agent_versioning` (off by default) and `retention` (on by default) answer `404` while their switch is off.
