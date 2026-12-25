"""Domain errors map to HTTP status codes through the single handler."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from apex.api.error_handlers import register_error_handlers
from apex.core.exceptions import (
    AuthenticationError,
    ForbiddenError,
    ServiceUnavailableError,
    TooManyRequestsError,
    NotFoundError,
    PayloadTooLargeError,
    ProcessingError,
    UnsupportedMediaError,
    ValidationError,
)


@pytest.mark.parametrize(
    "exc,code",
    [
        (NotFoundError("nf"), 404),
        (ValidationError("v"), 400),
        (UnsupportedMediaError("u"), 415),
        (PayloadTooLargeError("p"), 413),
        (ProcessingError("generic"), 500),
        (AuthenticationError("a"), 401),
        (ForbiddenError("f"), 403),
        (TooManyRequestsError("t"), 429),
        (ServiceUnavailableError("s"), 503),
    ],
)
def test_status_mapping(exc, code) -> None:
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/x")
    async def x():
        raise exc

    resp = TestClient(app).get("/x")
    assert resp.status_code == code
    assert resp.json() == {"detail": exc.message, "request_id": None}
