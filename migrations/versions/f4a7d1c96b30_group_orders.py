"""Group orders: the link, the friends who joined, and what each added

Revision ID: f4a7d1c96b30
Revises: e5b20c9f7a18
"""

import sqlalchemy as sa
from alembic import op

revision = "f4a7d1c96b30"
down_revision = "e5b20c9f7a18"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "groups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("link_hash", sa.String(), nullable=False),
        sa.Column("link_made_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("placed", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_groups_user_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_groups")),
        sa.UniqueConstraint("link_hash", name=op.f("uq_groups_link_hash")),
    )
    op.create_index(op.f("ix_groups_user_id"), "groups", ["user_id"], unique=False)
    op.create_index(
        "uq_groups_going_on",
        "groups",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_table(
        "group_guests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("secret_hash", sa.String(), nullable=False),
        sa.ForeignKeyConstraint(
            ["group_id"], ["groups.id"], name=op.f("fk_group_guests_group_id"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_group_guests")),
        sa.UniqueConstraint("secret_hash", name=op.f("uq_group_guests_secret_hash")),
    )
    op.create_index(op.f("ix_group_guests_group_id"), "group_guests", ["group_id"], unique=False)
    op.create_table(
        "group_shares",
        sa.Column("guest_id", sa.Integer(), nullable=False),
        sa.Column("dish_id", sa.String(), nullable=False),
        sa.Column("cart_id", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 50", name=op.f("ck_group_shares_quantity")),
        sa.ForeignKeyConstraint(
            ["cart_id", "dish_id"],
            ["cart_items.cart_id", "cart_items.dish_id"],
            name=op.f("fk_group_shares_cart_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["guest_id"],
            ["group_guests.id"],
            name=op.f("fk_group_shares_guest_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("guest_id", "dish_id", name=op.f("pk_group_shares")),
    )
    op.create_index("ix_group_shares_cart_id", "group_shares", ["cart_id", "dish_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_group_shares_cart_id", table_name="group_shares")
    op.drop_table("group_shares")
    op.drop_index(op.f("ix_group_guests_group_id"), table_name="group_guests")
    op.drop_table("group_guests")
    op.drop_index(
        "uq_groups_going_on", table_name="groups", postgresql_where=sa.text("ended_at IS NULL")
    )
    op.drop_index(op.f("ix_groups_user_id"), table_name="groups")
    op.drop_table("groups")
