"""Body-size limit middleware against a fake ASGI app."""

import json

from apex.api.body_limit import BodyLimits, body_limit_middleware

LIMITS = BodyLimits(general_bytes=100, upload_bytes=1000)
UPLOAD = "/api/v1/knowledge/knowledge-bases/abc/documents/upload-files"


def make_app():
    calls = []

    async def app(scope, receive, send):
        calls.append(scope["path"])
        total = 0
        while True:
            msg = await receive()
            total += len(msg.get("body", b""))
            if not msg.get("more_body"):
                break
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": str(total).encode()})

    return body_limit_middleware(app, lambda: LIMITS), calls


async def call(path, chunks, content_length=None):
    app, calls = make_app()
    headers = [] if content_length is None else [(b"content-length", str(content_length).encode())]
    scope = {"type": "http", "path": path, "headers": headers}
    queue = [
        {"type": "http.request", "body": c, "more_body": i < len(chunks) - 1}
        for i, c in enumerate(chunks)
    ]

    async def receive():
        return queue.pop(0)

    sent = []

    async def send(m):
        sent.append(m)

    await app(scope, receive, send)
    return sent, calls


def status_and_body(sent):
    return sent[0]["status"], sent[-1]["body"]


async def test_content_length_over_limit_rejected_without_calling_app():
    sent, calls = await call("/api/v1/agents", [b"x"], content_length=101)
    status, body = status_and_body(sent)
    assert status == 413 and calls == []
    payload = json.loads(body)
    assert "detail" in payload and payload["request_id"]


async def test_chunked_body_over_limit_rejected():
    sent, calls = await call("/api/v1/agents", [b"x" * 60, b"x" * 60])
    assert status_and_body(sent)[0] == 413
    assert sent[0]["type"] == "http.response.start"


async def test_under_limit_passes():
    sent, calls = await call("/api/v1/agents", [b"x" * 50, b"x" * 50], content_length=100)
    assert status_and_body(sent) == (200, b"100")
    assert calls == ["/api/v1/agents"]


async def test_upload_route_uses_upload_limit():
    sent, _ = await call(UPLOAD, [b"x" * 500], content_length=500)
    assert status_and_body(sent)[0] == 200
    sent, calls = await call(UPLOAD, [b"x"], content_length=1001)
    assert status_and_body(sent)[0] == 413 and calls == []


async def test_non_http_scope_passes_through():
    app, calls = make_app()

    async def noop(*_):
        return {}

    await app({"type": "lifespan", "path": "", "headers": []}, noop, noop)
    assert calls == [""]


def test_chat_paths_allow_base64_attachments_up_to_upload_size():
    for path in ("/api/v1/agents/abc/chat", "/api/v1/public/chat"):
        assert LIMITS.for_path(path) == 1333
    assert LIMITS.for_path("/api/v1/agents/abc/chat/extra") == 100
    assert LIMITS.for_path("/api/v1/agents") == 100


def test_pack_install_uses_the_upload_limit():
    assert LIMITS.for_path("/api/v1/packs/install") == 1000
    assert LIMITS.for_path("/api/v1/packs/install/") == 1000
    assert LIMITS.for_path("/api/v1/packs/demo/install") == 100
