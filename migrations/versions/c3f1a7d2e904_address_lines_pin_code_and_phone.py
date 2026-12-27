"""A second address line, a pin code and a phone number

Revision ID: c3f1a7d2e904
Revises: 552502eef09e

`address` stays and is the first line, so nothing in an existing account changes. The pin code and
the phone number are empty there until the profile is saved again, and always for eval users.
"""

import sqlalchemy as sa
from alembic import op

revision = "c3f1a7d2e904"
down_revision = "552502eef09e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users", sa.Column("address_line2", sa.String(), server_default="", nullable=False)
    )
    op.add_column("users", sa.Column("pin_code", sa.String(), nullable=True))
    op.add_column("users", sa.Column("phone", sa.String(), nullable=True))


def downgrade() -> None:
    for column in ("phone", "pin_code", "address_line2"):
        op.drop_column("users", column)
