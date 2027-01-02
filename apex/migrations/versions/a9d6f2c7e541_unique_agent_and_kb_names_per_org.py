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


def plan_renames(rows: list[tuple], existing: set[tuple]) -> list[tuple]:
    """(id, old_name, new_name) for every row whose (organization, name) repeats an older row's.

    `rows`: (id, organization_id, name) of the duplicated names, oldest first. `existing`: the
    (organization_id, name) pairs that already end in a " (n)" suffix; candidates skip those. The
    next number is tracked per (organization, name), so the work is linear in the rows. The base is
    cut so the result fits the column."""
    taken = set(existing)
    seen: set[tuple] = set()
    next_number: dict[tuple, int] = {}
    renames = []
    for row_id, org, name in rows:
        key = (org, name)
        if key not in seen:
            seen.add(key)
            continue
        number = next_number.get(key, 2)
        while True:
            suffix = f" ({number})"
            candidate = name[: NAME_LENGTH - len(suffix)] + suffix
            number += 1
            if (org, candidate) not in taken:
                break
        next_number[key] = number
        taken.add((org, candidate))
        renames.append((row_id, name, candidate))
    return renames


def dedupe_names(connection: sa.engine.Connection, table: str) -> None:
    """Rename duplicates. Locks the table against writes first so none slips in before the
    constraint is added; an agent's draft and version snapshots follow its new name."""
    connection.execute(sa.text(f"LOCK TABLE {table} IN EXCLUSIVE MODE"))
    rows = connection.execute(
        sa.text(
            f"SELECT id, organization_id, name FROM {table} WHERE (organization_id, name) IN "
            f"(SELECT organization_id, name FROM {table} GROUP BY organization_id, name HAVING count(*) > 1) "
            "ORDER BY created_at, id"
        )
    ).fetchall()
    if not rows:
        return
    suffixed = connection.execute(
        sa.text(f"SELECT organization_id, name FROM {table} WHERE name ~ ' \\([0-9]+\\)$'")
    ).fetchall()
    renames = plan_renames([tuple(r) for r in rows], {tuple(r) for r in suffixed})
    if not renames:
        return
    params = [{"id": i, "old": old, "new": new} for i, old, new in renames]
    connection.execute(sa.text(f"UPDATE {table} SET name = :new WHERE id = :id"), params)
    if table == "agents":
        connection.execute(
            sa.text(
                "UPDATE agents SET draft_config = jsonb_set(draft_config, '{name}', to_jsonb(CAST(:new AS text))) "
                "WHERE id = :id AND draft_config ->> 'name' = :old"
            ),
            params,
        )
        connection.execute(
            sa.text(
                "UPDATE agent_versions SET config = jsonb_set(config, '{name}', to_jsonb(CAST(:new AS text))) "
                "WHERE agent_id = :id AND config ->> 'name' = :old"
            ),
            params,
        )


def upgrade() -> None:
    connection = op.get_bind()
    for table, constraint in CONSTRAINTS.items():
        dedupe_names(connection, table)
        op.create_unique_constraint(constraint, table, ["organization_id", "name"])


def downgrade() -> None:
    for table, constraint in CONSTRAINTS.items():
        op.drop_constraint(constraint, table, type_="unique")
