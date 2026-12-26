"""What Genie remembers about people

Revision ID: 552502eef09e
Revises: dda62e45a2f2
"""

import sqlalchemy as sa
from alembic import op

revision = "552502eef09e"
down_revision = "dda62e45a2f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "memories",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("value", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('likes', 'dislikes', 'spice', 'diet')", name=op.f("ck_memories_kind")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_memories_user_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_memories")),
        sa.UniqueConstraint(
            "user_id", "kind", "value", name=op.f("uq_memories_user_id_kind_value")
        ),
    )


def downgrade() -> None:
    op.drop_table("memories")
