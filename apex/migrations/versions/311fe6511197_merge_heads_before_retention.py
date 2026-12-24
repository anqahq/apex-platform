"""merge heads before retention

Revision ID: 311fe6511197
Revises: add_org_quotas, add_rbac_roles
Create Date: 2026-06-26 00:44:13.954593

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '311fe6511197'
down_revision: Union[str, None] = ('add_org_quotas', 'add_rbac_roles')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
