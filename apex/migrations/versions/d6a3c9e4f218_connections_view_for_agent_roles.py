"""connections:view for every role that can see agents

Revision ID: d6a3c9e4f218
Revises: c5f2b8d3e107
Create Date: 2026-12-29 00:00:00.000000

``connections`` used to need only a login; it now needs ``connections:view``. Every role
(system or custom) holding an ``agents:*`` permission keeps seeing connections.
``roles.permissions`` is JSONB, so the jsonb operators below are correct (same as c5f2b8d3e107).
Downgrade removes ``connections:view`` from custom roles only (system roles had it before).
"""
from typing import Sequence, Union

from alembic import op

revision: str = "d6a3c9e4f218"
down_revision: Union[str, None] = "c5f2b8d3e107"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_HAS_AGENT_PERMISSION = (
    "EXISTS (SELECT 1 FROM jsonb_array_elements_text(permissions) AS p "
    "WHERE p LIKE 'agents:%')"
)

UPGRADE_SQL = (
    "UPDATE roles SET permissions = permissions || '[\"connections:view\"]'::jsonb "
    f"WHERE {_HAS_AGENT_PERMISSION} AND NOT permissions @> '[\"connections:view\"]'::jsonb"
)
DOWNGRADE_SQL = (
    "UPDATE roles SET permissions = permissions - 'connections:view' "
    f"WHERE is_system = false AND {_HAS_AGENT_PERMISSION}"
)


def upgrade() -> None:
    op.execute(UPGRADE_SQL)


def downgrade() -> None:
    op.execute(DOWNGRADE_SQL)
