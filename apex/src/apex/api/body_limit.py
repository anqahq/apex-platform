"""Pure ASGI middleware: reject oversized request bodies with 413 before they are parsed."""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from apex.api.middleware import REQUEST_ID_HEADER, resolve_request_id

MULTIPART_OVERHEAD_BYTES = 64 * 1024
UPLOAD_PATH = re.compile(
    r"^/api/v1/(knowledge/knowledge-bases/[^/]+/documents/upload-files|packs/install)/?$"
)
# Chat requests carry attachments as base64 inside JSON (4/3 of the raw size).
CHAT_PATH = re.compile(r"^/api/v1/(agents/[^/]+/chat|public/chat)/?$")


@dataclass(frozen=True)
class BodyLimits:
    general_bytes: int
    upload_bytes: int

    def for_path(self, path: str) -> int:
        if UPLOAD_PATH.match(path):
            return self.upload_bytes
        if CHAT_PATH.match(path):
            return max(self.general_bytes, self.upload_bytes * 4 // 3)
        return self.general_bytes


def limits_from_mb(max_request_body_mb: int, max_upload_size_mb: int) -> BodyLimits:
    return BodyLimits(
        general_bytes=max_request_body_mb * 1024 * 1024,
        upload_bytes=max_upload_size_mb * 1024 * 1024 + MULTIPART_OVERHEAD_BYTES,
    )


def declared_length(scope: Scope) -> int | None:
    for name, value in scope["headers"]:
        if name == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


def header_value(scope: Scope, header: str) -> str | None:
    wanted = header.lower().encode()
    return next((v.decode("latin-1") for k, v in scope["headers"] if k == wanted), None)


async def send_too_large(scope: Scope, send: Send, limit: int) -> None:
    request_id = resolve_request_id(header_value(scope, REQUEST_ID_HEADER))
    body = json.dumps(
        {"detail": f"Request body too large (max {limit} bytes)", "request_id": request_id}
    ).encode()
    await send({
        "type": "http.response.start",
        "status": 413,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (REQUEST_ID_HEADER.lower().encode(), request_id.encode()),
            (b"connection", b"close"),
        ],
    })
    await send({"type": "http.response.body", "body": body})


class BodyTooLarge(Exception):
    pass


def counting_receive(receive: Receive, limit: int) -> Receive:
    seen = 0

    async def wrapped() -> Message:
        nonlocal seen
        message = await receive()
        if message["type"] == "http.request":
            seen += len(message.get("body", b""))
            if seen > limit:
                raise BodyTooLarge
        return message

    return wrapped


def body_limit_middleware(app: ASGIApp, limits: Callable[[], BodyLimits]) -> ASGIApp:
    async def middleware(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await app(scope, receive, send)
            return
        limit = limits().for_path(scope["path"])
        declared = declared_length(scope)
        if declared is not None and declared > limit:
            await send_too_large(scope, send, limit)
            return

        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await app(scope, counting_receive(receive, limit), tracking_send)
        except BodyTooLarge:
            if started:
                raise
            await send_too_large(scope, send, limit)

    return middleware
