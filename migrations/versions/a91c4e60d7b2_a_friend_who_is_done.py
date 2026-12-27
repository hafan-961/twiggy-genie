"""Whether a friend in a group order has finished choosing

Revision ID: a91c4e60d7b2
Revises: f4a7d1c96b30
"""

import sqlalchemy as sa
from alembic import op

revision = "a91c4e60d7b2"
down_revision = "f4a7d1c96b30"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "group_guests", sa.Column("done", sa.Boolean(), server_default="false", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("group_guests", "done")
