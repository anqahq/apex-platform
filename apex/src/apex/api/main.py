"""FastAPI application entry point."""

import logging
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError, DisconnectionError, DatabaseError

# Load environment variables from .env file
# dotenv searches current directory and parent directories automatically
load_dotenv(override=True)

# Debug: Log if GROQ_API_KEY is loaded (for troubleshooting)
if os.getenv("GROQ_API_KEY"):
    print("✓ GROQ_API_KEY loaded from environment", flush=True)
else:
    print("⚠ GROQ_API_KEY not found in environment", flush=True)

from apex.api.dependencies import require_feature
from apex.api.error_handlers import register_error_handlers
from apex.api.v1.routes import agents, auth, chat, connections, evaluation, knowledge, model_refs, monitoring, schedules, tools, webhooks
from apex.api.v1.routes.meta import router as meta_router
from apex.api.v1.routes.manifest import router as manifest_router
from apex.api.v1.routes.api_keys import router as api_keys_router
from apex.api.v1.routes.audit_logs import router as audit_logs_router
from apex.api.v1.routes.roles import router as roles_router
from apex.api.v1.routes.orgs import router as orgs_router
from apex.api.health import read_migration_heads, router as health_router
from apex.api.v1.public import public_router
from apex.core.config import settings
from apex.core.database import close_db, engine
from apex.core.telemetry import setup_telemetry_safely, shutdown_telemetry

from apex.api.body_limit import body_limit_middleware, limits_from_mb
from apex.api.middleware import (
    REQUEST_ID_HEADER,
    get_request_id,
    request_id_middleware,
)
from apex.core.error_safety import log_exc_info, redact_secrets, safe_validation_errors
from apex.utils.logging import setup_logging
from redis.asyncio import Redis

_app_ready = False

# Configure logging so DEBUG/INFO etc. are visible (e.g. LOG_LEVEL=DEBUG in Docker)
setup_logging(debug=settings.debug, log_level=settings.log_level)

# Get loggers
logger = logging.getLogger("uvicorn.error")
access_logger = logging.getLogger("uvicorn.access")


async def connect_redis(url: str) -> Redis | None:
    """Create the Redis client; ``None`` (features degrade) when Redis is unreachable."""
    try:
        client = Redis.from_url(url, encoding="utf-8", decode_responses=True)
        await client.ping()
    except Exception as e:
        print(f"⚠ Redis connection failed, Redis-backed features disabled: {e}", flush=True)
        logger.error("Redis connection failed: %s", e, exc_info=True)
        return None
    print("✓ Redis connected", flush=True)
    return client


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager for startup and shutdown events."""
    # Startup
    print("=" * 80, flush=True)
    print("APEX API STARTING UP", flush=True)
    print("=" * 80, flush=True)
    logger.info("=" * 80)
    logger.info("APEX API STARTING UP")
    logger.info("=" * 80)
    logger.info("Enabled features: %s", ", ".join(sorted(settings.features)) or "(none)")
    
    from apex.ml.rag.openai_compatible_embeddings import EmbeddingDimensionError

    # Preload embedding model
    print("Preloading embedding model...", flush=True)
    logger.info(f"Preloading embedding model: {settings.embedding_model}")
    try:
        from apex.ml.rag.embeddings import (
            create_embedding_service_from_settings,
            probe_embedding_dimension,
        )
        from apex.storage.vector_store import create_vector_store
        
        # Preload embedding service
        embedding_service = create_embedding_service_from_settings()
        # Warm up the model with a dummy embedding to ensure it's loaded
        try:
            await probe_embedding_dimension(embedding_service, settings.embedding_dimension)
        except EmbeddingDimensionError:
            raise
        except Exception as probe_error:
            # Unreachable service: keep the instance and retry lazily on first use
            logger.warning(f"Embedding probe failed, will retry lazily: {probe_error}")
        
        # Preload vector store (pgvector or memory per config)
        vector_store = create_vector_store()
        
        # Store in app state for access by routes
        app.state.embedding_service = embedding_service
        app.state.vector_store = vector_store

        print(f"✓ Embedding model '{settings.embedding_model}' loaded successfully", flush=True)
        logger.info(f"Embedding model '{settings.embedding_model}' preloaded successfully")
    except EmbeddingDimensionError:
        logger.critical("Embedding dimension mismatch: fix EMBEDDING_DIMENSION or the model", exc_info=True)
        raise
    except Exception as e:
        print(f"⚠ Failed to preload embedding model: {e}", flush=True)
        logger.error(f"Failed to preload embedding model: {e}", exc_info=True)
        # Don't fail startup - allow lazy loading as fallback
        app.state.embedding_service = None
        app.state.vector_store = None

    # Redis backs rate limiting, login lockout, refresh tokens, quotas and /health
    app.state.redis = await connect_redis(settings.redis_url)

    # Conversation state store (postgres or memory, per CONVERSATION_STATE_BACKEND)
    from apex.core.database import AsyncSessionLocal
    from apex.services.embedding_model_check import warn_on_embedding_model_mismatch
    from apex.storage.conversation_state_store import build_conversation_state_store

    await warn_on_embedding_model_mismatch(AsyncSessionLocal, settings.embedding_model)

    app.state.conversation_state_store = build_conversation_state_store(
        settings.conversation_state_backend,
        AsyncSessionLocal,
        settings.conversation_state_ttl_seconds,
    )
    print(f"✓ Conversation state backend: {settings.conversation_state_backend}", flush=True)

    # Guardrail provider registry
    from apex.guardrails.registry import ProviderRegistry
    from apex.guardrails.providers.noop import NoopProvider
    from apex.guardrails.providers.pattern import PatternProvider

    guardrail_registry = ProviderRegistry()
    guardrail_registry.register(PatternProvider())
    guardrail_registry.register(NoopProvider())

    # Optional enterprise providers — registered only when env vars are configured
    if os.getenv("LAKERA_ENABLED", "").lower() in ("1", "true", "yes"):
        from apex.guardrails.providers.lakera import LakeraProvider
        guardrail_registry.register(LakeraProvider())
        print("✓ LakeraProvider registered", flush=True)

    if os.getenv("PERSPECTIVE_ENABLED", "").lower() in ("1", "true", "yes"):
        from apex.guardrails.providers.perspective import PerspectiveProvider
        guardrail_registry.register(PerspectiveProvider())
        print("✓ PerspectiveProvider registered", flush=True)

    app.state.guardrail_registry = guardrail_registry
    print("✓ Guardrail registry initialised (pattern + noop)", flush=True)
    logger.info("Guardrail registry initialised")

    try:
        app.state.migration_heads = read_migration_heads()
    except Exception as exc:
        app.state.migration_heads = None
        logger.warning("Could not read migration heads: %s", type(exc).__name__)

    global _app_ready
    _app_ready = True
    app.state.app_ready = True
    logger.info("Application ready")

    # Database schema is managed by Alembic migrations (run in Dockerfile before startup)
    yield
    # Shutdown
    if hasattr(app.state, "redis") and app.state.redis is not None:
        await app.state.redis.aclose()
    await shutdown_telemetry(app, engine)
    await close_db()


app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
    debug=settings.debug,
    lifespan=lifespan,
)

# Tracing is installed here (not in lifespan): middleware cannot be added once the app has started.
# No-op unless OTEL_EXPORTER_OTLP_ENDPOINT is set.
setup_telemetry_safely(app, engine, settings)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Configure appropriately for production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)

# Add request logging middleware
@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Log all incoming requests with error handling."""
    try:
        response = await call_next(request)
        if response.status_code == 422:
            access_logger.error(
                f'{request.client.host if request.client else "unknown"} - '
                f'"{request.method} {request.url.path} HTTP/1.1" {response.status_code} VALIDATION_ERROR'
            )
        return response
    except Exception as e:
        # Log the exception before re-raising so it can be handled by exception handlers
        logger.error(
            f"Unhandled exception in middleware for {request.method} {request.url.path}: {redact_secrets(str(e))}",
            exc_info=log_exc_info(e),
            extra={
                "method": request.method,
                "path": request.url.path,
                "client": request.client.host if request.client else "unknown",
            }
        )
        raise

# Registered last so it is the outermost user middleware (sets request_id for all others)
app.middleware("http")(request_id_middleware)

# Outermost: oversized bodies are rejected before any parsing or spooling
app.add_middleware(
    body_limit_middleware,
    limits=lambda: limits_from_mb(settings.max_request_body_mb, settings.max_upload_size_mb),
)

# Exception handler for database connection errors
@app.exception_handler(OperationalError)
async def database_operational_error_handler(request: Request, exc: OperationalError):
    """Handle database operational errors (connection failures, etc.)."""
    error_msg = redact_secrets(str(exc.orig) if hasattr(exc, 'orig') else str(exc))
    logger.error(
        f"Database operational error: {error_msg}",
        exc_info=True,
        extra={
            "method": request.method,
            "path": request.url.path,
            "error_type": type(exc).__name__,
            "error_message": redact_secrets(error_msg),
            "request_id": get_request_id(request),
        }
    )
    
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": "Database connection error. Please check database availability.",
            "error": "database_unavailable",
            "request_id": get_request_id(request),
        },
    )


@app.exception_handler(DisconnectionError)
async def database_disconnection_error_handler(request: Request, exc: DisconnectionError):
    """Handle database disconnection errors."""
    error_msg = redact_secrets(str(exc.orig) if hasattr(exc, 'orig') else str(exc))
    logger.error(
        f"Database disconnection error: {error_msg}",
        exc_info=True,
        extra={
            "method": request.method,
            "path": request.url.path,
            "error_type": type(exc).__name__,
            "error_message": redact_secrets(error_msg),
            "request_id": get_request_id(request),
        }
    )
    
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "detail": "Database connection lost. Please retry.",
            "error": "database_disconnected",
            "request_id": get_request_id(request),
        },
    )


@app.exception_handler(DatabaseError)
async def database_error_handler(request: Request, exc: DatabaseError):
    """Handle general database errors."""
    error_msg = redact_secrets(str(exc.orig) if hasattr(exc, 'orig') else str(exc))
    logger.error(
        f"Database error: {error_msg}",
        exc_info=True,
        extra={
            "method": request.method,
            "path": request.url.path,
            "error_type": type(exc).__name__,
            "error_message": redact_secrets(error_msg),
            "request_id": get_request_id(request),
        }
    )
    
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": "Database error occurred.",
            "error": "database_error",
            "request_id": get_request_id(request),
        },
    )


# Exception handler for validation errors
# FastAPI automatically calls this handler when RequestValidationError is raised
# during request body validation (before your endpoint function is called)
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Log validation error locations and types (never input values) and return them.

    This handler is automatically invoked by FastAPI when:
    - Request body doesn't match the expected Pydantic model
    - Required fields are missing
    - Field validation fails (e.g., min_length, max_length, type mismatches)
    """
    errors = safe_validation_errors(exc.errors())
    rid = get_request_id(request)
    summary = ", ".join(f"{'.'.join(map(str, e['loc']))}:{e['type']}" for e in errors)
    access_logger.error(
        f"VALIDATION_ERROR: {request.method} {request.url.path} [{summary}]",
        extra={"request_id": rid},
    )

    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": errors, "request_id": rid},
    )


register_error_handlers(app)


# Global exception handler for all unhandled exceptions
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Handle all unhandled exceptions with detailed logging."""
    error_type = type(exc).__name__
    error_msg = redact_secrets(str(exc))
    
    logger.error(
        f"Unhandled exception: {error_type}: {error_msg}",
        exc_info=log_exc_info(exc),
        extra={
            "method": request.method,
            "path": request.url.path,
            "client": request.client.host if request.client else "unknown",
            "error_type": error_type,
            "error_message": redact_secrets(error_msg),
            "request_id": get_request_id(request),
        }
    )
    
    # Print to stdout for immediate visibility
    print(
        f'\n{"="*80}\n'
        f'UNHANDLED EXCEPTION: {error_type}\n'
        f'Path: {request.method} {request.url.path}\n'
        f'Error: {error_msg}\n'
        f'{"="*80}\n',
        flush=True
    )
    
    rid = get_request_id(request)
    content: dict = {
        "detail": "An internal server error occurred.",
        "error": "internal_server_error",
        "request_id": rid,
    }
    if settings.debug:
        content["error_type"] = error_type
    headers = {REQUEST_ID_HEADER: rid} if rid else None
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, content=content, headers=headers
    )

# Include routers
app.include_router(auth.router, prefix="/api/v1")
app.include_router(knowledge.router, prefix="/api/v1")
app.include_router(agents.router, prefix="/api/v1")  # Router already has /agents prefix
app.include_router(connections.router, prefix="/api/v1")
app.include_router(model_refs.router, prefix="/api/v1")
app.include_router(tools.router, prefix="/api/v1")
app.include_router(evaluation.router, prefix="/api/v1")
app.include_router(monitoring.router, prefix="/api/v1")
app.include_router(chat.router, prefix="/api/v1/agents")  # Chat routes are under /agents
app.include_router(
    schedules.router, prefix="/api/v1/agents", dependencies=[Depends(require_feature("schedules"))]
)
app.include_router(
    webhooks.router, prefix="/api/v1", dependencies=[Depends(require_feature("webhooks"))]
)
app.include_router(api_keys_router, prefix="/api/v1")
app.include_router(audit_logs_router, prefix="/api/v1")
app.include_router(roles_router, prefix="/api/v1")
app.include_router(orgs_router, prefix="/api/v1")
app.include_router(meta_router, prefix="/api/v1")
app.include_router(manifest_router, prefix="/api/v1")

# Public runtime plane — safe to expose to the internet. No control-plane routes.
app.include_router(health_router)
app.include_router(public_router)


@app.get("/")
async def root():
    """Root endpoint."""
    return {"message": "Apex API", "version": "0.1.0"}


@app.get("/health")
async def health(request: Request):
    """Health check — verifies DB and Redis connectivity."""
    db_status = "ok"
    redis_status = "ok"

    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"

    redis = getattr(request.app.state, "redis", None)
    if redis is None:
        redis_status = "n/a"
    else:
        try:
            await redis.ping()
        except Exception:
            redis_status = "error"

    overall = "ok" if db_status == "ok" and redis_status in ("ok", "n/a") else "degraded"
    http_status = status.HTTP_200_OK if overall == "ok" else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(
        status_code=http_status,
        content={"status": overall, "db": db_status, "redis": redis_status},
    )


@app.get("/ready")
async def ready():
    """Readiness probe — returns 503 until startup is complete."""
    if _app_ready:
        return {"status": "ready"}
    return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, content={"status": "starting"})
