"""A name to call people by

Revision ID: 8694000c4cb6
Revises: 4226ac799f1a
"""

import sqlalchemy as sa
from alembic import op

revision = "8694000c4cb6"
down_revision = "4226ac799f1a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("pending_logins", "users"):
        op.add_column(table, sa.Column("name", sa.String(), server_default="", nullable=False))


def downgrade() -> None:
    for table in ("users", "pending_logins"):
        op.drop_column(table, "name")
