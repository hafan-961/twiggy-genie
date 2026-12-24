"""The cart. One per user, one restaurant at a time.

Every change locks the cart row, so it can't slip between the checks and the
insert inside place_order.
"""

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import geo, rules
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
    cart.restaurant_id = None
    cart.extra_allergens = []
    cart.max_total = None
    cart.version += 1


def delivery_address(user: User) -> str:
    return user.address or f"Central {user.city}"


def cart_total(rows: list[Row]) -> int:
    return sum(item.quantity * dish.price for item, dish, _ in rows)


def cart_eta(user: User, rows: list[Row]) -> int:
    """Dishes cook in parallel, so the slowest one sets the time."""
    restaurant = rows[0][2]
    km = geo.distance_km(user.lat, user.lng, restaurant.lat, restaurant.lng)
    return geo.eta_minutes(max(dish.prep_minutes for _, dish, _ in rows), km)


def cart_lines(rows: list[Row]) -> list[CartLine]:
    return [
        CartLine(
            dish_id=dish.id,
            name=dish.name,
            quantity=item.quantity,
            price=dish.price,
            line_total=item.quantity * dish.price,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            spice_level=dish.spice_level,
            allergens=dish.allergens,
        )
        for item, dish, _ in rows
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
        restaurant_id=rows[0][2].id if rows else None,
        restaurant_name=rows[0][2].name if rows else None,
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
    Allergies only accumulate; the latest money limit wins.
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


async def restore_limit(sessions: Sessions, user_id: int) -> None:
    """Drop what was said about money for this order, so that the budget counts again."""
    async with sessions() as session, session.begin():
        cart = await lock_cart(session, user_id)
        if cart.max_total is not None:
            cart.max_total = None
            cart.version += 1


async def change_cart(
    sessions: Sessions,
    user_id: int,
    change: CartChange,
    *,
    enforce_hours: bool = False,
    hold_to_limit: bool = False,
) -> CartView:
    """Add, set, remove (set 0) or swap a dish. Refused changes leave the items alone."""
    if change.mode == "set" and change.quantity is None:
        raise AppError("INVALID_INPUT", "mode=set needs a quantity (0 removes the dish).")
    await remember_limits(sessions, user_id, change.exclude_allergens, change.max_total)

    async with sessions() as session, session.begin():
        user = await session.get_one(User, user_id)
        cart = await lock_cart(session, user_id)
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
        if change.mode == "add":
            added = 1 if quantity is None else quantity
            if added == 0:
                raise AppError("INVALID_INPUT", "Use mode=set with quantity=0 to remove a dish.")
            quantity = added + (current.quantity if current else 0)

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
            if error := rules.block_reason(diner, restaurant, dish, enforce_hours=enforce_hours):
                raise error

            others = [item for key, item in items.items() if key != dish_id]
            if others and cart.restaurant_id != restaurant.id:
                if not change.replace_cart:
                    raise AppError(
                        "DIFFERENT_RESTAURANT",
                        "Your cart has dishes from another restaurant. Set replace_cart=true "
                        "to empty it first, if the user agrees.",
                    )
                for item in others:
                    await session.delete(items.pop(item.dish_id))
                before = 0  # a new cart starts from nothing
            cart.restaurant_id = restaurant.id
            if current is None:
                items[dish_id] = CartItem(cart_id=cart.id, dish_id=dish_id, quantity=quantity)
                session.add(items[dish_id])
            else:
                current.quantity = quantity

        if not items:
            cart.restaurant_id = None
            if cart.max_total == MAX_RUPEES:
                cart.max_total = None  # "no limit" was for the order that has just been emptied
        if hold_to_limit:
            await session.flush()
            total = cart_total(await cart_rows(session, cart.id))
            rules.check_order_limit(before, total, cart.max_total, user.default_budget)
        cart.version += 1
        await session.flush()
        return _build_view(user, cart, await cart_rows(session, cart.id), enforce_hours)
