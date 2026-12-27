"""Preview, confirmation ids, placing, tracking and cancelling (docs/plan.md, sections 5-6)."""

import hashlib
import json
import re
import secrets
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import groups, rules, simulator
from app.core.cart import (
    Row,
    cart_eta,
    cart_lines,
    cart_rows,
    cart_total,
    delivery_address,
    empty_cart,
    lock_cart,
    remember_limits,
)
from app.core.catalog import diner_for
from app.core.errors import AppError
from app.core.schemas import OrderLine, OrderView, Preview, StatusChange
from app.db.models import Cart, Confirmation, Dish, Order, OrderItem, Restaurant, User
from app.db.session import Sessions, read_only

CONFIRMATION_TTL = timedelta(minutes=10)
MOST_HABITS = 3
RECENT_ORDERS = 50  # enough to know what someone usually has
LABEL_NOTE = "Allergen information is the restaurant's own labelling."


def _snapshot_hash(user: User, cart: Cart, rows: list[Row]) -> str:
    """Everything the user saw and agreed to. If any of it changes, preview again."""
    snapshot = {
        "items": [(dish.id, item.quantity, dish.price) for item, dish, _ in rows],
        "address": [delivery_address(user), user.lat, user.lng],
        "diet": user.diet,
        "allergens": sorted({*user.allergens, *cart.extra_allergens}),
        "budget": user.default_budget,
        "max_total": cart.max_total,
    }
    return hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()


def _check_cart(user: User, cart: Cart, rows: list[Row], enforce_hours: bool) -> int:
    """Safety and money rules for a whole cart. Returns the total."""
    if not rows:
        raise AppError("CART_EMPTY", "Your cart is empty. Add a dish first.")
    diner = diner_for(user, cart.extra_allergens)
    for _, dish, restaurant in rows:
        if error := rules.block_reason(diner, restaurant, dish, enforce_hours=enforce_hours):
            raise error
    total = cart_total(rows)
    rules.check_request_limit(total, cart.max_total)
    return total


async def preview_order(
    sessions: Sessions, user_id: int, *, max_total: int | None = None, enforce_hours: bool = False
) -> Preview:
    """Check the cart and issue the confirmation id that place_order needs."""
    await remember_limits(sessions, user_id, [], max_total)
    async with sessions() as session, session.begin():
        user = await session.get_one(User, user_id)
        cart = await lock_cart(session, user_id)
        rows = await cart_rows(session, cart.id)
        total = _check_cart(user, cart, rows, enforce_hours)
        confirmation = Confirmation(
            id=secrets.token_urlsafe(24),
            user_id=user_id,
            cart_id=cart.id,
            cart_version=cart.version,
            snapshot_hash=_snapshot_hash(user, cart, rows),
            expires_at=datetime.now(UTC) + CONFIRMATION_TTL,
        )
        session.add(confirmation)
        return Preview(
            confirmation_id=confirmation.id,
            expires_at=confirmation.expires_at,
            items=cart_lines(rows),
            total=total,
            address=delivery_address(user),
            eta_minutes=cart_eta(user, rows),
            requires=rules.required_confirmations(total, user.default_budget),
            warnings=[*diner_for(user, cart.extra_allergens).allergens.warnings, LABEL_NOTE],
        )


def _check_flags(total: int, user: User, given: dict[str, bool]) -> None:
    required = rules.required_confirmations(total, user.default_budget)
    missing = [flag for flag in required if not given[flag]]
    if not missing:
        return
    ask = f"Ask the user to agree to Rs {total}, then call place_order again with " + " and ".join(
        f"{flag}=true" for flag in missing
    )
    if rules.CONFIRM_HIGH_VALUE in missing:
        raise AppError(
            "HIGH_VALUE_NOT_CONFIRMED",
            f"Orders over Rs {rules.HIGH_VALUE_LIMIT} need a yes. {ask}.",
        )
    raise AppError(
        "OVER_BUDGET_NOT_CONFIRMED", f"This is over the budget of Rs {user.default_budget}. {ask}."
    )


async def place_order(
    sessions: Sessions,
    user_id: int,
    confirmation_id: str,
    *,
    confirm_high_value: bool = False,
    confirm_over_budget: bool = False,
    enforce_hours: bool = False,
    step_seconds: int = 60,
) -> OrderView:
    """Place the previewed cart. One transaction: any refusal changes nothing."""
    async with sessions() as session, session.begin():
        user = await session.get_one(User, user_id)
        cart = await lock_cart(session, user_id)
        confirmation = await session.scalar(
            select(Confirmation).where(
                Confirmation.id == confirmation_id, Confirmation.user_id == user_id
            )
        )
        if confirmation is None:
            raise AppError("CONFIRMATION_INVALID", "Call preview_order to get a confirmation id.")
        if confirmation.used_at is not None:
            order_id = await session.scalar(
                select(Order.id).where(Order.confirmation_id == confirmation.id)
            )
            raise AppError("CONFIRMATION_USED", f"Already used for order {order_id}.")
        if confirmation.expires_at <= datetime.now(UTC):
            raise AppError("CONFIRMATION_EXPIRED", "Call preview_order again.")
        changed = AppError(
            "CART_CHANGED", "Your cart or profile changed. Call preview_order again."
        )
        if confirmation.cart_version != cart.version:
            raise changed

        rows = await cart_rows(session, cart.id)
        total = _check_cart(user, cart, rows, enforce_hours)
        if confirmation.snapshot_hash != _snapshot_hash(user, cart, rows):
            raise changed
        _check_flags(
            total,
            user,
            {
                rules.CONFIRM_HIGH_VALUE: confirm_high_value,
                rules.CONFIRM_OVER_BUDGET: confirm_over_budget,
            },
        )

        confirmation.used_at = datetime.now(UTC)
        order = Order(
            user_id=user_id,
            total=total,
            address=delivery_address(user),
            eta_minutes=cart_eta(user, rows),
            placed_at=datetime.now(UTC),
            confirmation_id=confirmation.id,
        )
        session.add(order)
        await session.flush()
        session.add_all(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                name=dish.name,
                price=dish.price,
                quantity=item.quantity,
            )
            for item, dish, _ in rows
        )
        await empty_cart(session, cart)
        await groups.end(session, user_id, placed=True)
        await session.flush()
        return await _order_view(session, order, step_seconds)


def _ordered(order_ids: list[int]) -> Select[tuple[OrderItem, Restaurant]]:
    """The dishes of these orders, each with the restaurant it is from."""
    return (
        select(OrderItem, Restaurant)
        .join(Dish, Dish.id == OrderItem.dish_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(OrderItem.order_id.in_(order_ids))
        .order_by(OrderItem.dish_id)
    )


async def _order_view(session: AsyncSession, order: Order, step_seconds: int) -> OrderView:
    now = datetime.now(UTC)
    items = await session.execute(_ordered([order.id]))
    reached = simulator.timeline(order.placed_at, order.cancelled_at, now, step_seconds)
    status = reached[-1][0]
    note = (
        f"Demo: the status is simulated and sped up, reaching DELIVERED "
        f"{simulator.clock_seconds(step_seconds)} seconds after ordering. "
        f"The delivery estimate is {order.eta_minutes} minutes."
    )
    return OrderView(
        order_id=order.id,
        status=status,
        items=[
            OrderLine(
                dish_id=item.dish_id,
                name=item.name,
                restaurant_id=restaurant.id,
                restaurant_name=restaurant.name,
                quantity=item.quantity,
                price=item.price,
            )
            for item, restaurant in items
        ],
        total=order.total,
        address=order.address,
        eta_minutes=order.eta_minutes,
        placed_at=order.placed_at,
        timeline=[StatusChange(status=s, at=at) for s, at in reached],
        seconds_to_delivery=0
        if status == simulator.CANCELLED
        else simulator.seconds_to_delivery(order.placed_at, now, step_seconds),
        cancellable=status in simulator.CANCELLABLE,
        status_note=None if status == simulator.CANCELLED else note,
    )


async def _own_order(
    session: AsyncSession, user_id: int, order_id: int | None, *, lock: bool = False
) -> Order:
    """The user's order, or their latest. Other users' orders look like they don't exist."""
    query = select(Order).where(Order.user_id == user_id)
    if order_id is None:
        query = query.order_by(Order.id.desc()).limit(1)
    else:
        query = query.where(Order.id == order_id)
    if lock:
        query = query.with_for_update()
    order = await session.scalar(query)
    if order is None:
        never = "You haven't placed an order yet."
        raise AppError("NOT_FOUND", never if order_id is None else "No such order.")
    return order


async def often_ordered(session: AsyncSession, user_id: int) -> list[str]:
    """The dishes that are in at least two of their orders, the most ordered first. "Butter Chicken
    (Large)" and "(Regular)" are the same to them."""
    mine = Order.user_id == user_id, Order.cancelled_at.is_(None)
    latest = select(Order.id).where(*mine).order_by(Order.id.desc()).limit(RECENT_ORDERS)
    rows = select(OrderItem.order_id, OrderItem.name).where(OrderItem.order_id.in_(latest))
    each = {(order_id, rules.dish_kind(name)) for order_id, name in await session.execute(rows)}
    times = Counter(kind for _, kind in sorted(each, reverse=True))
    return [kind for kind, count in times.most_common(MOST_HABITS) if count > 1]


async def _usual_order(session: AsyncSession, user_id: int, query: str | None) -> tuple[Order, int]:
    """From the restaurant they order from most, the dishes they have most, and how often they had
    exactly that. The latest wins a tie.
    `query` is a restaurant or a dish it must include."""
    user = await session.get_one(User, user_id)
    recent = await session.scalars(
        select(Order)
        .distinct()  # there is a row for each of its dishes
        .join(OrderItem, OrderItem.order_id == Order.id)
        .join(Dish, Dish.id == OrderItem.dish_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(
            Order.user_id == user_id,
            Order.cancelled_at.is_(None),
            Restaurant.city == user.city,
        )
        .order_by(Order.id.desc())
        .limit(RECENT_ORDERS)
    )
    recent = {order.id: order for order in recent}
    names, places, dishes = defaultdict(str), defaultdict(set), defaultdict(frozenset)
    for item, restaurant in await session.execute(_ordered(list(recent))):
        names[item.order_id] += f" {restaurant.name} {item.name}".lower()
        places[item.order_id].add(restaurant.id)
        dishes[item.order_id] |= {(item.dish_id, item.quantity)}

    # Without a last "s", so that "dosas" and "Meghana's" match as well.
    words = [word.rstrip("s") for word in re.findall(r"\w+", (query or "").lower())]
    orders = [order_id for order_id in recent if all(word in names[order_id] for word in words)]
    if not orders:
        never = "You haven't placed an order yet."
        raise AppError("NOT_FOUND", "You haven't ordered that before." if query else never)

    visits = Counter(place for order_id in orders for place in places[order_id])
    times = Counter(dishes[order_id] for order_id in orders)

    def how_usual(order_id: int) -> tuple[int, int, int]:
        favourite = max(visits[place] for place in places[order_id])
        return favourite, times[dishes[order_id]], order_id

    usual = max(orders, key=how_usual)
    return recent[usual], times[dishes[usual]]


async def track_order(
    sessions: Sessions,
    user_id: int,
    order_id: int | None = None,
    *,
    usual: bool = False,
    query: str | None = None,
    step_seconds: int = 60,
) -> OrderView:
    """The order with this id, or their latest, or with `usual` the one they place most often."""
    async with read_only(sessions) as session:
        if not usual:
            order = await _own_order(session, user_id, order_id)
            return await _order_view(session, order, step_seconds)
        order, times = await _usual_order(session, user_id, query)
        view = await _order_view(session, order, step_seconds)
        return view.model_copy(update={"times": times})


async def list_orders(
    sessions: Sessions, user_id: int, *, step_seconds: int = 60
) -> list[OrderView]:
    async with read_only(sessions) as session:
        orders = await session.scalars(
            select(Order).where(Order.user_id == user_id).order_by(Order.id.desc()).limit(20)
        )
        return [await _order_view(session, order, step_seconds) for order in list(orders)]


async def cancel_order(
    sessions: Sessions, user_id: int, order_id: int, *, step_seconds: int = 60
) -> OrderView:
    async with sessions() as session, session.begin():
        order = await _own_order(session, user_id, order_id, lock=True)
        view = await _order_view(session, order, step_seconds)
        if not view.cancellable:
            raise AppError(
                "NOT_CANCELLABLE",
                f"The order is {view.status}. Only PLACED or ACCEPTED orders can be cancelled.",
            )
        order.cancelled_at = datetime.now(UTC)
        return await _order_view(session, order, step_seconds)
