"""Database tables (see docs/plan.md, section 2)."""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    MetaData,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy import text as sql
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

NAMING = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING)
    type_annotation_map = {datetime: DateTime(timezone=True), list[str]: ARRAY(String)}


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("diet IN ('veg', 'jain', 'eggetarian', 'nonveg')", name="diet"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # Empty for eval users, and if Facebook or X didn't give one.
    email: Mapped[str | None] = mapped_column(unique=True)
    # What Genie calls them. Empty for eval users, and from before we asked.
    name: Mapped[str] = mapped_column(server_default="")
    password_hash: Mapped[str | None]  # empty if they log in with Google, Facebook or X
    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(server_default=sql("'{}'"))
    city: Mapped[str]
    address: Mapped[str] = mapped_column(server_default="")  # the first line
    address_line2: Mapped[str] = mapped_column(server_default="")
    # Empty for eval users, over the API if not given, and from before we asked.
    pin_code: Mapped[str | None]
    phone: Mapped[str | None]  # 10 digits, without +91. Never leaves the user's own profile
    lat: Mapped[float]
    lng: Mapped[float]
    default_budget: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Token(Base):
    __tablename__ = "tokens"

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]


class Memory(Base):
    """Something a user told Genie about their taste. See app/core/memory.py."""

    __tablename__ = "memories"
    __table_args__ = (
        CheckConstraint("kind IN ('likes', 'dislikes', 'spice', 'diet')", name="kind"),
        UniqueConstraint("user_id", "kind", "value"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str]
    value: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class SocialLogin(Base):
    """A Google, Facebook or X account that logs a user in."""

    __tablename__ = "social_logins"

    provider: Mapped[str] = mapped_column(primary_key=True)
    # The provider's own id for them. Never the email: that can change hands.
    subject: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class PendingLogin(Base):
    """Someone new, whom Google, Facebook or X vouched for. They become a user once they have said
    what they eat: a guess could offer them the wrong food."""

    __tablename__ = "pending_logins"

    token_hash: Mapped[str] = mapped_column(primary_key=True)
    provider: Mapped[str]
    subject: Mapped[str]
    email: Mapped[str | None]
    name: Mapped[str] = mapped_column(server_default="")  # to fill in for them
    expires_at: Mapped[datetime]


class Restaurant(Base):
    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    # Untrusted dataset text. It is stored but never sent to a client or a model.
    description: Mapped[str] = mapped_column(Text)
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]

    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant", order_by="Dish.id")


class Dish(Base):
    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str]]
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")


class Cart(Base):
    __tablename__ = "carts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), unique=True)
    extra_allergens: Mapped[list[str]] = mapped_column(server_default=sql("'{}'"))
    max_total: Mapped[int | None]
    version: Mapped[int] = mapped_column(server_default="1")


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint("quantity BETWEEN 1 AND 50", name="quantity"),)

    cart_id: Mapped[int] = mapped_column(
        ForeignKey("carts.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int]
    added: Mapped[int] = mapped_column(Identity())  # the order the dishes are listed in
    past_limit: Mapped[int] = mapped_column(server_default="0")  # added while the limit was off


class Group(Base):
    """A cart that friends add to from a shared link. See app/core/groups.py."""

    __tablename__ = "groups"
    __table_args__ = (
        # One at a time for each host
        Index(
            "uq_groups_going_on", "user_id", unique=True, postgresql_where=sql("ended_at IS NULL")
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    link_hash: Mapped[str] = mapped_column(unique=True)
    link_made_at: Mapped[datetime]
    expires_at: Mapped[datetime]
    ended_at: Mapped[datetime | None]
    placed: Mapped[bool] = mapped_column(server_default=sql("false"))  # it ended with an order


class GroupGuest(Base):
    """A friend who opened the link. They have no account, only a secret in their browser."""

    __tablename__ = "group_guests"

    id: Mapped[int] = mapped_column(primary_key=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]  # typed by a stranger: never for a model
    secret_hash: Mapped[str] = mapped_column(unique=True)
    done: Mapped[bool] = mapped_column(server_default=sql("false"))  # they have chosen


class GroupShare(Base):
    """How many of a dish in the cart a friend added. The cart's own row is the truth: without it
    there is no share, and app/core/shares.py keeps the shares within its quantity."""

    __tablename__ = "group_shares"
    __table_args__ = (
        ForeignKeyConstraint(
            ["cart_id", "dish_id"], ["cart_items.cart_id", "cart_items.dish_id"], ondelete="CASCADE"
        ),
        Index("ix_group_shares_cart_id", "cart_id", "dish_id"),
        CheckConstraint("quantity BETWEEN 1 AND 50", name="quantity"),
    )

    guest_id: Mapped[int] = mapped_column(
        ForeignKey("group_guests.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(primary_key=True)
    cart_id: Mapped[int]
    quantity: Mapped[int]


class Confirmation(Base):
    __tablename__ = "confirmations"

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    cart_id: Mapped[int] = mapped_column(ForeignKey("carts.id", ondelete="CASCADE"))
    cart_version: Mapped[int]
    snapshot_hash: Mapped[str]
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    total: Mapped[int]
    address: Mapped[str]
    eta_minutes: Mapped[int]
    placed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    cancelled_at: Mapped[datetime | None]
    # Unique, so one confirmation can never create two orders.
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)


class OrderItem(Base):
    __tablename__ = "order_items"

    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True
    )
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    name: Mapped[str]
    price: Mapped[int]
    quantity: Mapped[int]


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
