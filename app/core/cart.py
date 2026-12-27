"""The cart. One per user, with dishes from any of the restaurants in their city.

Every change locks the cart row, so it can't slip between the checks and the
insert inside place_order.
"""

from collections.abc import Iterable

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import contact, geo, rules, shares
from app.core.catalog import diner_for
from app.core.errors import AppError
from app.core.schemas import MAX_RUPEES, CartChange, CartLine, CartView, Limits
from app.db.models import Cart, CartItem, Dish, Restaurant, User
from app.db.session import Sessions, read_only

MAX_QUANTITY = 50
Row = tuple[CartItem, Dish, Restaurant]


async def lock_cart(session: AsyncSession, user_id: int) -> Cart:
    """Create the user's cart if needed and hold it until the transaction ends."""
    await session.execute(
        insert(Cart).values(user_id=user_id).on_conflict_do_nothing(index_elements=["user_id"])
    )
    return await session.scalar(select(Cart).where(Cart.user_id == user_id).with_for_update())


async def cart_rows(session: AsyncSession, cart_id: int) -> list[Row]:
    result = await session.execute(
        select(CartItem, Dish, Restaurant)
        .join(Dish, Dish.id == CartItem.dish_id)
        .join(Restaurant, Restaurant.id == Dish.restaurant_id)
        .where(CartItem.cart_id == cart_id)
        .order_by(CartItem.added)
    )
    return [tuple(row) for row in result]


async def empty_cart(session: AsyncSession, cart: Cart) -> None:
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.extra_allergens = []
    cart.max_total = None
    cart.version += 1


def delivery_address(user: User) -> str:
    return contact.full_address(user.address, user.address_line2, user.city, user.pin_code)


def cart_total(rows: list[Row]) -> int:
    return sum(item.quantity * dish.price for item, dish, _ in rows)


def cart_eta(user: User, rows: list[Row]) -> int:
    """Restaurants cook and deliver at the same time, so the slowest dish sets the time."""
    return max(
        geo.eta_minutes(
            dish.prep_minutes,
            geo.distance_km(user.lat, user.lng, restaurant.lat, restaurant.lng),
        )
        for _, dish, restaurant in rows
    )


def cart_lines(rows: list[Row]) -> list[CartLine]:
    return [
        CartLine(
            dish_id=dish.id,
            name=dish.name,
            restaurant_id=restaurant.id,
            restaurant_name=restaurant.name,
            quantity=item.quantity,
            price=dish.price,
            line_total=item.quantity * dish.price,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            spice_level=dish.spice_level,
            allergens=dish.allergens,
        )
        for item, dish, restaurant in rows
    ]


def _build_view(user: User, cart: Cart, rows: list[Row], enforce_hours: bool) -> CartView:
    diner = diner_for(user, cart.extra_allergens)
    total = cart_total(rows)
    warnings = list(diner.allergens.warnings)
    for _, dish, restaurant in rows:
        if error := rules.block_reason(diner, restaurant, dish, enforce_hours=enforce_hours):
            warnings.append(f"Remove {dish.name} ({dish.id}): {error.message}")
    if cart.max_total is not None and total > cart.max_total:
        warnings.append(f"Over your limit of Rs {cart.max_total} for this order.")
    return CartView(
        items=cart_lines(rows),
        total=total,
        eta_minutes=cart_eta(user, rows) if rows else None,
        warnings=warnings,
        requires=rules.required_confirmations(total, user.default_budget),
        limits=Limits(
            diet=user.diet,
            allergens=sorted({*user.allergens, *cart.extra_allergens}),
            default_budget=user.default_budget,
            max_total=cart.max_total,
            city=user.city,
            address=delivery_address(user),
        ),
    )


async def view_cart(sessions: Sessions, user_id: int, *, enforce_hours: bool = False) -> CartView:
    async with read_only(sessions) as session:
        user = await session.get_one(User, user_id)
        cart = await session.scalar(select(Cart).where(Cart.user_id == user_id))
        if cart is None:
            return _build_view(user, Cart(extra_allergens=[]), [], enforce_hours)
        return _build_view(user, cart, await cart_rows(session, cart.id), enforce_hours)


async def remember_limits(
    sessions: Sessions, user_id: int, exclude_allergens: list[str], max_total: int | None
) -> None:
    """Store limits the user stated, in their own transaction.

    They must stick even when the change that carried them is refused.
    Allergies only accumulate, until allow_again; the latest money limit wins.
    """
    added = {a.strip().lower() for a in exclude_allergens if a.strip()}
    if not added and max_total is None:
        return
    async with sessions() as session, session.begin():
        cart = await lock_cart(session, user_id)
        allergens = sorted({*cart.extra_allergens, *added})
        new_max = max_total if max_total is not None else cart.max_total
        if allergens != cart.extra_allergens or new_max != cart.max_total:
            cart.extra_allergens = allergens
            cart.max_total = new_max
            cart.version += 1


async def forget_earlier_limit(sessions: Sessions, user_id: int) -> None:
    """A new chat: "under 300" was said in another one, maybe days ago, and about what they wanted
    then. "No limit" stays, because that is about the dishes in the cart now."""
    async with sessions() as session, session.begin():
        cart = await lock_cart(session, user_id)
        if cart.max_total not in (None, MAX_RUPEES):
            cart.max_total = None
            cart.version += 1


async def restore_limit(sessions: Sessions, user_id: int) -> None:
    """Drop what was said about money for this order, so that the budget counts again. If it was
    switched off, what was added past it comes out, the last dish first."""
    async with sessions() as session, session.begin():
        user = await session.get_one(User, user_id)
        cart = await lock_cart(session, user_id)
        if cart.max_total is None:
            return
        was_off, cart.max_total = cart.max_total == MAX_RUPEES, None
        cart.version += 1
        if was_off and user.default_budget is not None:
            await _fit(session, await cart_rows(session, cart.id), user.default_budget)
            await session.flush()
            await shares.trim(session, cart.id)


async def _fit(session: AsyncSession, rows: list[Row], limit: int) -> None:
    over = cart_total(rows) - limit
    # First what was added while the limit was off. The rest only if that isn't enough, as after
    # a dish was added by an assistant, which may go over it.
    for only_past_limit in (True, False):
        for item, dish, _ in reversed(rows):
            most = item.past_limit if only_past_limit else item.quantity
            taken = min(most, max(0, -(-over // dish.price)))
            item.quantity -= taken
            item.past_limit = max(0, item.past_limit - taken)
            over -= taken * dish.price
    for item, _, _ in rows:
        item.past_limit = 0
        if item.quantity == 0:
            await session.delete(item)


async def allow_again(sessions: Sessions, user_id: int, names: Iterable[str] | None) -> set[str]:
    """Stop leaving out what was said in a chat. None: all of it. The profile stays as it is, and
    what it still rules out is returned."""
    async with sessions() as session, session.begin():
        user = await session.get_one(User, user_id)
        cart = await lock_cart(session, user_id)
        gone = _avoided(cart.extra_allergens if names is None else names)
        kept = set()
        for each in cart.extra_allergens:  # "nuts" without "peanut" is "tree_nut"
            avoided = _avoided([each])
            kept |= avoided - gone if avoided & gone else {each}
        if kept != set(cart.extra_allergens):
            cart.extra_allergens = sorted(kept)
            cart.version += 1
        return gone & _avoided(user.allergens)


def _avoided(names: Iterable[str]) -> set[str]:
    found = rules.parse_allergens(names)
    return {*found.tags, *found.name_terms}


async def change_cart(
    sessions: Sessions,
    user_id: int,
    change: CartChange,
    *,
    enforce_hours: bool = False,
    hold_to_limit: bool = False,
) -> CartView:
    """Add, set, remove (set 0) or swap a dish. Refused changes leave the items alone.
    `hold_to_limit`: also refuse one that takes the order over the user's limit or budget."""
    if change.mode == "set" and change.quantity is None:
        raise AppError("INVALID_INPUT", "mode=set needs a quantity (0 removes the dish).")
    await remember_limits(sessions, user_id, change.exclude_allergens, change.max_total)

    async with sessions() as session, session.begin():
        user = await session.get_one(User, user_id)
        cart = await lock_cart(session, user_id)
        await apply_change(
            session, user, cart, change, enforce_hours=enforce_hours, hold_to_limit=hold_to_limit
        )
        return _build_view(user, cart, await cart_rows(session, cart.id), enforce_hours)


async def apply_change(
    session: AsyncSession,
    user: User,
    cart: Cart,
    change: CartChange,
    *,
    enforce_hours: bool,
    hold_to_limit: bool,
    less_is_fine: bool = False,
) -> None:
    """The change itself, on a cart that the caller has locked. `less_is_fine`: taking some out is
    allowed even if the dish can't be ordered any more, such as when its restaurant has closed."""
    items = {
        item.dish_id: item
        for item in await session.scalars(select(CartItem).where(CartItem.cart_id == cart.id))
    }
    dish_id = change.dish_id.strip().upper()
    quantity = change.quantity
    before = cart_total(await cart_rows(session, cart.id))

    if change.replace_dish_id:
        old = items.pop(change.replace_dish_id.strip().upper(), None)
        if old is None:
            raise AppError("NOT_FOUND", "The dish to replace isn't in your cart.")
        quantity = old.quantity if quantity is None else quantity
        await session.delete(old)
        await session.flush()

    current = items.get(dish_id)
    had = current.quantity if current else 0
    if change.mode == "add":
        added = 1 if quantity is None else quantity
        if added == 0:
            raise AppError("INVALID_INPUT", "Use mode=set with quantity=0 to remove a dish.")
        quantity = added + had

    if quantity == 0:
        if current is None and not change.replace_dish_id:
            raise AppError("NOT_FOUND", "That dish isn't in your cart.")
        if current is not None:
            await session.delete(items.pop(dish_id))
    else:
        if quantity > MAX_QUANTITY:
            raise AppError("INVALID_INPUT", f"At most {MAX_QUANTITY} of one dish.")
        dish = await session.get(Dish, dish_id)
        if dish is None:
            raise AppError("NOT_FOUND", "No dish with that id. Use get_menu to find one.")
        restaurant = await session.get_one(Restaurant, dish.restaurant_id)
        diner = diner_for(user, cart.extra_allergens)
        error = rules.block_reason(diner, restaurant, dish, enforce_hours=enforce_hours)
        if error and not (less_is_fine and quantity < had):
            raise error

        if current is None:
            current = CartItem(cart_id=cart.id, dish_id=dish_id, quantity=quantity, past_limit=0)
            items[dish_id] = current
            session.add(current)
        current.quantity = quantity
        if quantity < had or cart.max_total == MAX_RUPEES:
            current.past_limit = max(0, current.past_limit + quantity - had)

    if not items and cart.max_total == MAX_RUPEES:
        cart.max_total = None  # "no limit" was for the order that has just been emptied
    if hold_to_limit:
        await session.flush()
        total = cart_total(await cart_rows(session, cart.id))
        rules.check_order_limit(before, total, cart.max_total, user.default_budget)
    cart.version += 1
    await session.flush()
    if quantity < had:
        await shares.trim(session, cart.id)
