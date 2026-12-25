"""Request-id middleware: honour a sane X-Request-ID or generate a UUID."""

import re
import uuid
from contextvars import ContextVar

from fastapi import Request
from starlette.responses import Response

REQUEST_ID_HEADER = "X-Request-ID"
_SANE = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)


def resolve_request_id(incoming: str | None) -> str:
    return incoming if incoming and _SANE.fullmatch(incoming) else str(uuid.uuid4())


def get_request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


async def request_id_middleware(request: Request, call_next) -> Response:
    rid = resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
    request.state.request_id = rid
    token = request_id_var.set(rid)
    try:
        response: Response = await call_next(request)
    finally:
        request_id_var.reset(token)
    response.headers[REQUEST_ID_HEADER] = rid
    return response
