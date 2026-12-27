"""How many of a dish were added while the limit was off

Revision ID: e5b20c9f7a18
Revises: c3f1a7d2e904

So that turning the limit back on takes out those, and not what was in the cart before.
"""

import sqlalchemy as sa
from alembic import op

revision = "e5b20c9f7a18"
down_revision = "c3f1a7d2e904"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "cart_items", sa.Column("past_limit", sa.Integer(), server_default="0", nullable=False)
    )


def downgrade() -> None:
    op.drop_column("cart_items", "past_limit")
