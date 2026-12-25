"""Orders from several restaurants

Every dish has its restaurant, so a cart and an order don't need one of their own.

Revision ID: dda62e45a2f2
Revises: 8694000c4cb6
"""

import sqlalchemy as sa
from alembic import op

revision = "dda62e45a2f2"
down_revision = "8694000c4cb6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("carts", "orders"):
        op.drop_constraint(op.f(f"fk_{table}_restaurant_id"), table, type_="foreignkey")
        op.drop_column(table, "restaurant_id")


def downgrade() -> None:
    for table, items, key in (
        ("carts", "cart_items", "cart_id"),
        ("orders", "order_items", "order_id"),
    ):
        op.add_column(table, sa.Column("restaurant_id", sa.String(), nullable=True))
        # There is room for one restaurant only, so the first of several is kept.
        op.execute(
            f"UPDATE {table} SET restaurant_id = (SELECT min(dishes.restaurant_id) FROM {items} "
            f"JOIN dishes ON dishes.id = {items}.dish_id WHERE {items}.{key} = {table}.id)"
        )
        op.create_foreign_key(
            op.f(f"fk_{table}_restaurant_id"), table, "restaurants", ["restaurant_id"], ["id"]
        )
    op.alter_column("orders", "restaurant_id", nullable=False)
