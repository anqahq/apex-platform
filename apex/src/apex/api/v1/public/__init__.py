"""Public runtime plane — routes reachable by external, non-member callers.

All routes here are authenticated by get_agent_session (per-agent public token),
never by get_current_user_from_token. No control-plane route is ever mounted here.
"""

from fastapi import APIRouter

from apex.api.v1.public import chat, manifest

public_router = APIRouter(prefix="/api/v1/public")
public_router.include_router(manifest.router)
public_router.include_router(chat.router)
