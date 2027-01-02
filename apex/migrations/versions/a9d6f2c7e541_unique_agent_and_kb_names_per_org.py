"""unique agent and knowledge base names per organization

Revision ID: a9d6f2c7e541
Revises: f8c5e1b6d430
Create Date: 2027-01-05 00:00:00.000000

Existing duplicates are renamed first (the oldest keeps its name, later ones become
"<name> (2)", "<name> (3)", ...), then the unique constraints are added. Downgrade drops the
constraints; it does not undo the renames.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a9d6f2c7e541"
down_revision: Union[str, None] = "f8c5e1b6d430"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

NAME_LENGTH = 255
CONSTRAINTS = {"agents": "uq_agents_org_name", "knowledge_bases": "uq_knowledge_bases_org_name"}


def plan_renames(rows: list[tuple]) -> list[tuple]:
    """(id, new_name) for every row whose (organization, name) repeats an older row's.

    `rows`: (id, organization_id, name) ordered oldest first. Suffixed names skip any name the
    organization already uses, and the base is cut so the result fits the column."""
    taken = {(org, name) for _, org, name in rows}
    seen: set[tuple] = set()
    renames = []
    for row_id, org, name in rows:
        if (org, name) not in seen:
            seen.add((org, name))
            continue
        number = 2
        while True:
            suffix = f" ({number})"
            candidate = name[: NAME_LENGTH - len(suffix)] + suffix
            if (org, candidate) not in taken:
                break
            number += 1
        taken.add((org, candidate))
        renames.append((row_id, candidate))
    return renames


def dedupe_names(connection: sa.engine.Connection, table: str) -> None:
    rows = connection.execute(
        sa.text(f"SELECT id, organization_id, name FROM {table} ORDER BY created_at, id")
    ).fetchall()
    for row_id, new_name in plan_renames([tuple(r) for r in rows]):
        connection.execute(
            sa.text(f"UPDATE {table} SET name = :name WHERE id = :id"), {"name": new_name, "id": row_id}
        )


def upgrade() -> None:
    connection = op.get_bind()
    for table, constraint in CONSTRAINTS.items():
        dedupe_names(connection, table)
        op.create_unique_constraint(constraint, table, ["organization_id", "name"])


def downgrade() -> None:
    for table, constraint in CONSTRAINTS.items():
        op.drop_constraint(constraint, table, type_="unique")
