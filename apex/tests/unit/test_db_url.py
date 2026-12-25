"""Plain Postgres URLs are normalised to the asyncpg driver for migrations."""

import pytest

from apex.core.db_url import to_asyncpg_url


@pytest.mark.parametrize(
    "url,expected",
    [
        ("postgresql://u:p@h:5432/d", "postgresql+asyncpg://u:p@h:5432/d"),
        ("postgres://u:p@h/d", "postgresql+asyncpg://u:p@h/d"),
        ("postgresql+asyncpg://u:p@h/d", "postgresql+asyncpg://u:p@h/d"),
        ("sqlite:///x.db", "sqlite:///x.db"),
    ],
)
def test_to_asyncpg_url(url: str, expected: str) -> None:
    assert to_asyncpg_url(url) == expected
