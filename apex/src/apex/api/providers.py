"""Shared FastAPI dependencies for the knowledge stack (vector store, embeddings, service)."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from apex.api.dependencies import get_current_principal, get_current_user_token
from apex.core.config import settings
from apex.core.database import get_db
from apex.core.exceptions import AuthenticationError, NotFoundError
from apex.core.security import decode_access_token
from apex.ml.rag.embeddings import EmbeddingServiceLike, create_embedding_service_from_settings
from apex.models.knowledge import KnowledgeBase
from apex.models.user import User
from apex.repositories.knowledge_repository import (
    DocumentRepository,
    KnowledgeBaseRepository,
)
from apex.repositories.role_repository import RoleRepository
from apex.repositories.sso_repository import SsoConfigRepository
from apex.repositories.tool_repository import ToolRepository
from apex.repositories.user_repository import MembershipRepository, UserRepository
from apex.core.signup import effective_allow_signup
from apex.services.model_bootstrap import build_model_bootstrap
from apex.services.auth_service import AuthService
from apex.services.auth_tokens import AssertionReplayGuard, LoginThrottle, RefreshTokenStore
from apex.services.role_service import RoleService
from apex.services.knowledge_service import KnowledgeService
from apex.storage.vector_store import ApexVectorStore, create_vector_store

# Fallback process-wide instances, used when app.state has none preloaded.
_vector_store: ApexVectorStore | None = None
_embedding_service: EmbeddingServiceLike | None = None


def get_vector_store(request: Request) -> ApexVectorStore:
    """Vector store from app state, else a lazily created process-wide fallback."""
    preloaded = getattr(request.app.state, "vector_store", None)
    if preloaded:
        return preloaded

    global _vector_store
    if _vector_store is None:
        _vector_store = create_vector_store()
    return _vector_store


def get_embedding_service(request: Request) -> EmbeddingServiceLike:
    """Embedding service from app state, else a lazily created process-wide fallback."""
    preloaded = getattr(request.app.state, "embedding_service", None)
    if preloaded:
        return preloaded

    global _embedding_service
    if _embedding_service is None:
        _embedding_service = create_embedding_service_from_settings()
    return _embedding_service


def get_knowledge_base_repository(
    db: AsyncSession = Depends(get_db),
) -> KnowledgeBaseRepository:
    return KnowledgeBaseRepository(db)


def get_knowledge_service(
    db: AsyncSession = Depends(get_db),
    vector_store: ApexVectorStore = Depends(get_vector_store),
    embedding_service: EmbeddingServiceLike = Depends(get_embedding_service),
) -> KnowledgeService:
    return KnowledgeService(
        knowledge_base_repo=KnowledgeBaseRepository(db),
        document_repo=DocumentRepository(db),
        tool_repo=ToolRepository(db),
        vector_store=vector_store,
        embedding_service=embedding_service,
    )


async def get_owned_knowledge_base(
    kb_id: UUID,
    kb_repo: KnowledgeBaseRepository = Depends(get_knowledge_base_repository),
    principal: dict = Depends(get_current_principal),
) -> KnowledgeBase:
    """Return the KB in the path, or 404 unless it belongs to the principal's org."""
    kb = await kb_repo.get(kb_id)
    if kb is None or kb.organization_id != UUID(str(principal["org_id"])):
        raise NotFoundError("Knowledge base not found")
    return kb


def get_auth_service(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AuthService:
    redis = getattr(request.app.state, "redis", None)
    return AuthService(
        session=db,
        users=UserRepository(db),
        memberships=MembershipRepository(db),
        sso_configs=SsoConfigRepository(db),
        role_repo=RoleRepository(db),
        role_service=RoleService(db),
        refresh_tokens=RefreshTokenStore(redis),
        throttle=LoginThrottle(redis),
        assertion_replay=AssertionReplayGuard(redis),
        allow_signup=effective_allow_signup(settings.allow_signup, settings.environment),
        model_bootstrap=build_model_bootstrap(db),
    )


async def get_current_user(
    token: str = Depends(get_current_user_token),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Get current authenticated user from JWT token."""
    token_data = decode_access_token(token)
    if not token_data:
        raise AuthenticationError("Invalid token")
    user = await UserRepository(db).get(UUID(token_data.sub))
    if not user or not user.is_active:
        raise AuthenticationError("User not found or inactive")
    return user


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
CurrentUser = Annotated[User, Depends(get_current_user)]
KnowledgeServiceDep = Annotated[KnowledgeService, Depends(get_knowledge_service)]
OwnedKnowledgeBase = Annotated[KnowledgeBase, Depends(get_owned_knowledge_base)]
