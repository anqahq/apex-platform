"""Turn a per-organization unique-name violation into a 409."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.exc import IntegrityError

from apex.core.exceptions import ConflictError

AGENT_NAME_CONSTRAINT = "uq_agents_org_name"
KNOWLEDGE_BASE_NAME_CONSTRAINT = "uq_knowledge_bases_org_name"


@asynccontextmanager
async def conflict_on(constraint: str, message: str) -> AsyncIterator[None]:
    """Raise ConflictError(message) if the block violates `constraint`; other errors pass through."""
    try:
        yield
    except IntegrityError as error:
        if constraint not in str(error.orig):
            raise
        raise ConflictError(message) from error


def agent_name_taken(name: object):
    return conflict_on(AGENT_NAME_CONSTRAINT, f"Agent {name!r} already exists")


def knowledge_base_name_taken(name: object):
    return conflict_on(KNOWLEDGE_BASE_NAME_CONSTRAINT, f"Knowledge base {name!r} already exists")
