"""Application configuration."""

import ipaddress
from functools import lru_cache
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from apex.core.features import DEFAULT_FEATURES, parse_features

Network = ipaddress.IPv4Network | ipaddress.IPv6Network


@lru_cache(maxsize=8)
def parse_trusted_proxies(raw: str) -> tuple[Network, ...]:
    networks: list[Network] = []
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            networks.append(ipaddress.ip_network(part, strict=False))
        except ValueError as exc:
            raise ValueError(
                f"APEX_TRUSTED_PROXIES entry {part!r} is not an IP address or CIDR network"
            ) from exc
    return tuple(networks)


class Settings(BaseSettings):
    """Application settings."""

    # Database
    # Default uses 'postgres' service name for Docker, override with DATABASE_URL env var for local dev
    database_url: str = "postgresql+asyncpg://postgres:postgres@postgres:5432/apex_db"
    
    # Migration control
    # Set to False in production to run migrations manually or via init container
    run_migrations_on_startup: bool = True
    
    # JWT
    secret_key: str = "your-secret-key-change-in-production"
    # Fernet key(s) for stored provider API keys (APEX_ENCRYPTION_KEY); comma-separated list = rotation
    apex_encryption_key: str = ""
    # Server environment variables a connection may use as its provider key (comma-separated).
    # Empty = none: tenants paste their own keys. Opt in on single-tenant servers only.
    apex_shared_key_env_vars: str = ""
    # Allow loopback/private/compose-internal hosts as base_url for ollama/openai_compatible
    apex_allow_private_model_urls: bool = False
    # First registration on the server gets this model (connection + model ref + default judge).
    # The key is stored encrypted like a pasted key; APEX_BOOTSTRAP_* is never readable as a shared env key.
    apex_bootstrap_provider: str = ""
    apex_bootstrap_model: str = ""
    apex_bootstrap_base_url: str = ""
    apex_bootstrap_api_key: SecretStr | None = None
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # Auth hardening
    login_max_attempts: int = 10       # failed logins before lockout
    login_lockout_minutes: int = 15    # lockout window

    # Input validation
    max_upload_size_mb: int = 50
    packs_dir: str = ""  # built-in packs folder; empty: <repo>/packs
    max_request_body_mb: int = 2  # every route except uploads and chat (chat: 4/3 of max_upload_size_mb for base64 attachments)
    max_pdf_pages: int = 500
    max_chat_message_chars: int = 8000

    # Application
    app_name: str = "Apex API"
    debug: bool = False
    # Log level: DEBUG, INFO, WARNING, ERROR (set LOG_LEVEL=DEBUG in Docker to see all logs)
    log_level: str = "INFO"

    # OpenTelemetry tracing: off unless an OTLP/HTTP endpoint is set (OTEL_EXPORTER_OTLP_ENDPOINT)
    otel_exporter_otlp_endpoint: str | None = None
    otel_service_name: str = "apex-api"
    otel_sample_ratio: float = 1.0

    # Optional Langfuse export of the LLM spans (OTLP/HTTP); nothing is sent unless all three are set
    langfuse_host: str | None = None
    langfuse_public_key: str | None = None
    langfuse_secret_key: SecretStr | None = None
    
    # Runtime environment; test doubles (mock LLM provider, fake embeddings) require "test"
    environment: str = "development"

    # Open self-registration (APEX_ALLOW_SIGNUP); unset = on in development/test, off elsewhere
    allow_signup: bool | None = Field(default=None, validation_alias="APEX_ALLOW_SIGNUP")

    # Agent runtime implementation (AGENT_RUNTIME)
    agent_runtime: Literal["langgraph"] = "langgraph"

    # Hard time budget (seconds) for one agent run, retries included (AGENT_DEADLINE_SECONDS)
    agent_deadline_seconds: float = 300.0
    # HTTP timeout (seconds) of one provider request, so the runtime retry can act (PROVIDER_REQUEST_TIMEOUT_SECONDS)
    provider_request_timeout_seconds: float = 60.0

    # Embedding configuration
    # "openai_compatible" (default, e.g. the TEI `embeddings` compose service) | "local" (alias "huggingface",
    # needs the `local-embeddings` extra); "fake" is only honoured when environment == "test"
    embedding_provider: str = "openai_compatible"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_batch_size: int = 32
    # openai_compatible backend: POST {embedding_base_url}/embeddings (EMBEDDING_BASE_URL, EMBEDDING_API_KEY)
    embedding_base_url: str = "http://localhost:8080/v1"
    embedding_api_key: str = ""
    # Prepended to search queries (used by retrieval)
    embedding_query_prefix: str = ""

    # Conversation state backend: "postgres" (durable, default) or "memory" (in-process dict; tests and local dev)
    conversation_state_backend: str = "postgres"

    # Redis (rate limits, login lockout, refresh tokens, quota counters)
    redis_url: str = "redis://localhost:6379/0"
    conversation_state_ttl_seconds: int = 86400  # 1 day
    jobs_retention_days: int = 14  # succeeded/dead jobs older than this are purged

    # Public runtime plane — rate limit applied per (agent_id, token_id)
    public_chat_rate_limit_per_min: int = 20

    # Control-plane API keys — higher ceiling than interactive user sessions
    api_key_rate_limit_per_min: int = 600

    # Evaluation: LLM judge (no defaults; explicit judge_config_id or inline_judge_config required)
    judge_model: str = ""
    judge_provider: str = ""
    judge_api_key_env_var: str = ""

    # Public base URL for this API — used to derive SAML SP entity_id and acs_url.
    # Also the only source of the SAML request URL checks (Destination/ACS), never the Host header.
    # Set it to the origin browsers and the IdP use (the portal origin when the portal proxies /api).
    public_base_url: str = "http://localhost:8000"

    # Portal frontend URL — used for SSO post-login redirect.
    # Override in production: PORTAL_URL=https://app.example.com
    portal_url: str = "http://localhost:3000"

    # SAML SP signing cert/key (optional — only needed if the IdP requires signed AuthnRequests).
    # Provide as PEM content (not file paths). Leave blank if not needed.
    saml_sp_cert: str = ""
    saml_sp_key: str = ""

    # Feature switches: comma-separated names (schedules, webhooks, sso, custom_roles,
    # retention). Setting it replaces the default; empty = all off.
    apex_features: str = DEFAULT_FEATURES

    # Reverse proxies whose X-Forwarded-For is believed (comma list of IPs/CIDRs). Empty = trust none.
    apex_trusted_proxies: str = ""

    @field_validator("apex_trusted_proxies")
    @classmethod
    def _check_trusted_proxies(cls, value: str) -> str:
        parse_trusted_proxies(value)
        return value

    @field_validator("public_base_url")
    @classmethod
    def _check_public_base_url(cls, value: str) -> str:
        parts = urlsplit(value.strip())
        try:
            parts.port
        except ValueError:
            raise ValueError("PUBLIC_BASE_URL has an invalid port") from None
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError(
                "PUBLIC_BASE_URL must be an absolute http(s) URL with a host, e.g. https://apex.example.com"
            )
        return value.strip()

    @property
    def features(self) -> frozenset[str]:
        return parse_features(self.apex_features)

    # Retention: minimum days to keep audit logs (compliance floor — PUT /retention rejects below this)
    retention_audit_floor_days: int = 30

    # Vector store: "pgvector" (persistent, same DB) or "memory" (in-memory, dev only)
    vector_store_type: str = "pgvector"
    # Embedding dimension must match the model (e.g. all-MiniLM-L6-v2 = 384)
    embedding_dimension: int = 384
    # Table name for pgvector store (easy to change if migrating to another schema)
    vector_embeddings_table: str = "vector_embeddings"
    # Retrieval: "vector" (cosine only) or "hybrid" (full-text + vector, RRF; pgvector only)
    search_mode: str = "vector"
    # Optional cross-encoder rerank (TEI /rerank) of the top fused results; off by default
    reranker_enabled: bool = False
    reranker_base_url: str = "http://reranker:8080"
    reranker_model: str = "BAAI/bge-reranker-base"
    rerank_top_n: int = 20

    model_config = SettingsConfigDict(
        env_file=".env",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
