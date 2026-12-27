"""Who added what to a shared cart: how many of each dish came from each friend. The rest is the
host's own. The cart's rows are the truth, and the shares follow them."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CartItem, GroupShare


async def write(
    session: AsyncSession, cart_id: int, guest_id: int, dish_id: str, quantity: int
) -> None:
    """Set a friend's share. The dish has to be in the cart, unless it is 0."""
    mine = await session.get(GroupShare, (guest_id, dish_id), populate_existing=True)
    if quantity == 0:
        if mine is not None:
            await session.delete(mine)
            await session.flush()
        return
    await session.execute(
        insert(GroupShare)
        .values(cart_id=cart_id, guest_id=guest_id, dish_id=dish_id, quantity=quantity)
        .on_conflict_do_update(index_elements=["guest_id", "dish_id"], set_={"quantity": quantity})
    )


async def trim(session: AsyncSession, cart_id: int) -> None:
    """After there is less of a dish: what is gone was the host's own first, and then from the
    friend who joined last. When a dish goes altogether, the database drops its shares."""
    rows = await session.execute(
        select(GroupShare.guest_id, GroupShare.dish_id, GroupShare.quantity, CartItem.quantity)
        .join(
            CartItem,
            (CartItem.cart_id == GroupShare.cart_id) & (CartItem.dish_id == GroupShare.dish_id),
        )
        .where(GroupShare.cart_id == cart_id)
        .order_by(GroupShare.guest_id)
    )
    left: dict[str, int] = {}
    for guest_id, dish_id, share, there_are in rows.all():
        kept = min(share, left.setdefault(dish_id, there_are))
        left[dish_id] -= kept
        if kept < share:
            await write(session, cart_id, guest_id, dish_id, kept)
