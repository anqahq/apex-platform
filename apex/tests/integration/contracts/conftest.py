"""Contract tests reuse the API integration fixtures (test doubles, client, org/KB builders)."""

from tests.integration.api.conftest import (  # noqa: F401
    _dispose_engine,
    _test_doubles,
    client,
    kb_with_docs,
    org_with_agent,
)
