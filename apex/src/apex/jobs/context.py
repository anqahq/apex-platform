"""Types shared by job handlers and the worker."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from apex.runtime.contract import AgentRuntime


@dataclass(frozen=True)
class JobContext:
    session_factory: async_sessionmaker[AsyncSession]
    settings: Any
    attempt: int
    runtime_factory: Callable[[], AgentRuntime]
    extend_lease: Callable[[], Awaitable[None]]


Handler = Callable[[dict, JobContext], Awaitable[None]]
HandlerRegistry = Mapping[str, Handler]
