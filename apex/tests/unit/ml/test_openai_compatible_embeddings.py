import json

import httpx
import pytest

from apex.ml.rag.embeddings import create_embedding_service
from apex.ml.rag.openai_compatible_embeddings import (
    EmbeddingDimensionError,
    OpenAICompatibleEmbeddable,
)


def make(handler, dim=3, **kw):
    return OpenAICompatibleEmbeddable(
        base_url="http://emb/v1",
        model="m",
        dimension=dim,
        api_key="k",
        retry_backoff=0,
        transport=httpx.MockTransport(handler),
        **kw,
    )


def ok(request: httpx.Request, dim=3) -> httpx.Response:
    inputs = json.loads(request.content)["input"]
    # reversed order to prove the client sorts by index
    data = [{"index": i, "embedding": [float(i)] * dim} for i in range(len(inputs))][::-1]
    return httpx.Response(200, json={"data": data})


async def test_batches_and_order():
    calls = []

    def handler(request):
        calls.append(request)
        return ok(request)

    e = make(handler, batch_size=2)
    out = await e.embed(["a", "b", "c"])
    assert [len(json.loads(c.content)["input"]) for c in calls] == [2, 1]
    assert out["embeddings"] == [[0.0] * 3, [1.0] * 3, [0.0] * 3]
    assert calls[0].url.path == "/v1/embeddings"
    assert calls[0].headers["authorization"] == "Bearer k"


async def test_dimension_mismatch():
    e = make(lambda r: ok(r, dim=5))
    with pytest.raises(EmbeddingDimensionError):
        await e.embed("x")


async def test_retries_then_succeeds():
    n = {"c": 0}

    def handler(request):
        n["c"] += 1
        return httpx.Response(503) if n["c"] < 3 else ok(request)

    out = await make(handler).embed("x")
    assert n["c"] == 3 and len(out["embeddings"]) == 1


async def test_retry_exhausted_and_no_retry_on_4xx():
    n = {"c": 0}

    def down(request):
        n["c"] += 1
        return httpx.Response(500)

    with pytest.raises(httpx.HTTPStatusError):
        await make(down, max_retries=2).embed("x")
    assert n["c"] == 3

    n["c"] = 0

    def bad(request):
        n["c"] += 1
        return httpx.Response(401)

    with pytest.raises(httpx.HTTPStatusError):
        await make(bad).embed("x")
    assert n["c"] == 1


def test_factory_aliases_and_validation():
    with pytest.raises(ValueError):
        create_embedding_service("openai_compatible", "m", 8, "development")
    svc = create_embedding_service(
        "openai_compatible", "m", 8, "development", base_url="http://x/v1", dimension=3
    )
    assert svc.embedding_model is not None
