"""Group orders: friends add dishes to someone's cart from a shared link, without an account.

The host is the user whose cart it is. A guest is a friend with the link: they can see the dishes
that suit the host's rules, and add, change and take out their own. Nothing here previews, places
or reads an order, and what guests are shown leaves out the host's address, budget and food rules.

Every change locks the host's cart first, so two at once can't get past a limit, and an order that
is being placed ends the group before the next change is looked at.
"""

import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import catalog, shares
from app.core.auth import hash_token
from app.core.cart import apply_change, cart_rows, lock_cart
from app.core.errors import AppError
from app.core.names import first_name
from app.core.schemas import (
    CartChange,
    FriendItem,
    GroupDish,
    GroupLine,
    GroupView,
    GuestView,
    Invitation,
    JoinedFriend,
    WhoAdded,
)
from app.db.models import Cart, CartItem, Dish, Group, GroupGuest, GroupShare, User
from app.db.session import Sessions, read_only

LINK_HOURS = 6
MOST_GUESTS = 10
MOST_PIECES = 10  # of one dish, for each guest
MOST_DISHES = 10  # different ones, for each guest
KEPT_FOR = timedelta(days=1)  # after it expired. So that guests can still be told it's over
NO_NAME = "Your friend"  # hosts from before we asked for a name

ENDED = "This group order has ended. Ask your friend for a new link."
# In a guest's words. The cart's own say what the host spends and what they are allergic to.
REFUSALS = {
    "LIMIT_EXCEEDED": (
        "GROUP_LIMIT",
        "That is more than this group order can take. Choose something cheaper, or remove a dish.",
    ),
    "ALLERGEN_BLOCKED": ("NOT_FOR_GROUP", "That dish doesn't fit the group's food rules."),
    "DIET_BLOCKED": ("NOT_FOR_GROUP", "That dish doesn't fit the group's food rules."),
    "OTHER_CITY": ("NOT_FOR_GROUP", "That restaurant doesn't deliver to this group."),
    "NOT_FOUND": ("NOT_FOUND", "There is no such dish."),
}
AS_IT_IS = ("RESTAURANT_CLOSED", "INVALID_INPUT")


def _host_name(user: User) -> str:
    return first_name(user.name) if user.name else NO_NAME


def _going_on():
    return Group.ended_at.is_(None), Group.expires_at > datetime.now(UTC)


# --- the host ---


async def start(sessions: Sessions, user_id: int) -> tuple[str, GroupView]:
    """A link for friends. If a group is going on, it gets a new link and the old one lets nobody
    else in. Only the hash is stored, so a link can't be shown again later."""
    link = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    async with sessions() as session, session.begin():
        cart = await lock_cart(session, user_id)
        group = await session.scalar(select(Group).where(Group.user_id == user_id, *_going_on()))
        if group is None:
            await end(session, user_id)  # one that has expired
            await session.execute(delete(Group).where(Group.expires_at < now - KEPT_FOR))
            group = Group(user_id=user_id)
            session.add(group)
        group.link_hash = hash_token(link)
        group.link_made_at = now
        group.expires_at = now + timedelta(hours=LINK_HOURS)
        await session.flush()
        return link, await _group_view(session, group, cart.id)


async def view(sessions: Sessions, user_id: int) -> GroupView | None:
    """The host's group, if one is going on."""
    async with read_only(sessions) as session:
        group = await session.scalar(select(Group).where(Group.user_id == user_id, *_going_on()))
        if group is None:
            return None
        cart_id = await session.scalar(select(Cart.id).where(Cart.user_id == user_id))
        return await _group_view(session, group, cart_id)


async def stop(sessions: Sessions, user_id: int) -> None:
    """The dishes stay in the cart, as the host's own."""
    async with sessions() as session, session.begin():
        await lock_cart(session, user_id)
        await end(session, user_id)


async def end(session: AsyncSession, user_id: int, *, placed: bool = False) -> None:
    """The caller has locked the cart."""
    ended = await session.scalars(
        update(Group)
        .where(Group.user_id == user_id, Group.ended_at.is_(None))
        .values(ended_at=datetime.now(UTC), placed=placed)
        .returning(Group.id)
    )
    guests = select(GroupGuest.id).where(GroupGuest.group_id.in_(ended.all()))
    await session.execute(delete(GroupShare).where(GroupShare.guest_id.in_(guests)))


async def _group_view(session: AsyncSession, group: Group, cart_id: int) -> GroupView:
    friends = await session.execute(
        select(GroupGuest.id, GroupGuest.name, GroupGuest.done)
        .where(GroupGuest.group_id == group.id)
        .order_by(GroupGuest.id)
    )
    added = await session.execute(
        select(GroupShare.guest_id, Dish.id, Dish.name, GroupShare.quantity)
        .join(Dish, Dish.id == GroupShare.dish_id)
        .join(GroupGuest, GroupGuest.id == GroupShare.guest_id)
        .join(
            CartItem,
            (CartItem.cart_id == GroupShare.cart_id) & (CartItem.dish_id == GroupShare.dish_id),
        )
        .where(GroupGuest.group_id == group.id, GroupShare.cart_id == cart_id)
        .order_by(CartItem.added)
    )
    items: dict[int, list[FriendItem]] = {}
    for guest_id, dish_id, name, quantity in added:
        item = FriendItem(dish_id=dish_id, name=name, quantity=quantity)
        items.setdefault(guest_id, []).append(item)
    return GroupView(
        link_made_at=group.link_made_at,
        expires_at=group.expires_at,
        room_for=MOST_GUESTS,
        friends=[
            JoinedFriend(name=name, done=done, items=items.get(id_, []))
            for id_, name, done in friends
        ],
    )


# --- the guests ---


async def _group_of_link(session: AsyncSession, link: str) -> Group:
    group = await session.scalar(
        select(Group)
        .where(Group.link_hash == hash_token(link), *_going_on())
        .execution_options(populate_existing=True)
    )
    if group is None:
        raise AppError("GROUP_ENDED", ENDED)
    return group


async def invitation(sessions: Sessions, link: str) -> Invitation:
    """What a link says before someone joins: who asks, and where."""
    async with read_only(sessions) as session:
        group = await _group_of_link(session, link)
        host = await session.get_one(User, group.user_id)
        return Invitation(host=_host_name(host), city=host.city)


async def join(sessions: Sessions, link: str, name: str) -> tuple[str, GuestView]:
    """Let a friend in. The secret is what makes them this guest from now on: names can be the
    same as someone's, and ids can be guessed."""
    secret = secrets.token_urlsafe(32)
    async with sessions() as session, session.begin():
        group = await _group_of_link(session, link)
        host = await session.get_one(User, group.user_id)
        await lock_cart(session, host.id)
        group = await _group_of_link(session, link)  # it may have ended while we waited
        there = await session.scalars(
            select(GroupGuest.name).where(GroupGuest.group_id == group.id)
        )
        names = there.all()
        if len(names) >= MOST_GUESTS:
            raise AppError(
                "GROUP_FULL", f"{MOST_GUESTS} friends have joined, and that is the most."
            )
        taken = {each.casefold() for each in (*names, _host_name(host), "you")}
        if name.casefold() in taken:
            raise AppError("NAME_TAKEN", f"That name is taken here. Add a letter, like {name} K.")
        guest = GroupGuest(group_id=group.id, name=name, secret_hash=hash_token(secret), done=False)
        session.add(guest)
        await session.flush()
        return secret, await _guest_view(session, guest, group, host)


async def guest_id_for_secret(session: AsyncSession, secret: str) -> int | None:
    return await session.scalar(
        select(GroupGuest.id).where(GroupGuest.secret_hash == hash_token(secret))
    )


async def _group_of_guest(session: AsyncSession, guest_id: int) -> tuple[GroupGuest, Group, User]:
    """The one place that lets a guest at anything. Only while the group is going on."""
    row = await session.execute(
        select(GroupGuest, Group, User)
        .join(Group, Group.id == GroupGuest.group_id)
        .join(User, User.id == Group.user_id)
        .where(GroupGuest.id == guest_id)
        .execution_options(populate_existing=True)
    )
    found = row.one_or_none()
    if found is None:
        raise AppError("GROUP_ENDED", ENDED)
    guest, group, host = found
    if group.placed:
        raise AppError("GROUP_PLACED", "The order has been placed, so nothing can be added now.")
    if group.ended_at is not None or group.expires_at <= datetime.now(UTC):
        raise AppError("GROUP_ENDED", ENDED)
    return guest, group, host


async def guest_view(sessions: Sessions, guest_id: int) -> GuestView:
    async with read_only(sessions) as session:
        return await _guest_view(session, *await _group_of_guest(session, guest_id))


async def _guest_view(
    session: AsyncSession, guest: GroupGuest, group: Group, host: User
) -> GuestView:
    cart_id = await session.scalar(select(Cart.id).where(Cart.user_id == host.id))
    added = await session.execute(
        select(GroupShare.dish_id, GroupGuest.id, GroupGuest.name, GroupShare.quantity)
        .join(GroupGuest, GroupGuest.id == GroupShare.guest_id)
        .where(GroupGuest.group_id == group.id)
        .order_by(GroupGuest.id)
    )
    friends: dict[str, list[WhoAdded]] = {}
    for dish_id, guest_id, name, quantity in added:
        who = WhoAdded(name=name, quantity=quantity, you=guest_id == guest.id)
        friends.setdefault(dish_id, []).append(who)
    lines = []
    for item, dish, restaurant in await cart_rows(session, cart_id):
        theirs = friends.get(dish.id, [])
        # Read without a lock, so a share may be from a moment later than its row.
        own = item.quantity - sum(who.quantity for who in theirs)
        by_host = [WhoAdded(name=_host_name(host), quantity=own)] if own > 0 else []
        lines.append(
            GroupLine(
                dish_id=dish.id,
                name=dish.name,
                restaurant_name=restaurant.name,
                price=dish.price,
                quantity=item.quantity,
                mine=sum(who.quantity for who in theirs if who.you),
                added_by=[*by_host, *theirs],
            )
        )
    return GuestView(
        host=_host_name(host),
        city=host.city,
        name=guest.name,
        done=guest.done,
        expires_at=group.expires_at,
        items=lines,
    )


async def guest_dishes(
    sessions: Sessions, guest_id: int, *, enforce_hours: bool = False
) -> list[GroupDish]:
    """What a guest can choose from. Without the distance and the delivery time: from a few of
    those, anyone could work out where the host lives."""
    async with read_only(sessions) as session:
        _, _, host = await _group_of_guest(session, guest_id)
        diner = await catalog.load_diner(session, host.id)
        dishes = await catalog.dishes(session, diner, enforce_hours=enforce_hours)
        return [
            GroupDish(**dish.model_dump(include=set(GroupDish.model_fields))) for dish in dishes
        ]


async def set_mine(
    sessions: Sessions, guest_id: int, dish_id: str, quantity: int, *, enforce_hours: bool = False
) -> GuestView:
    """How many of a dish this guest wants. 0 takes theirs out. What others added stays."""
    dish_id = dish_id.strip().upper()
    if quantity > MOST_PIECES:
        raise AppError("INVALID_INPUT", f"At most {MOST_PIECES} of one dish.")
    async with sessions() as session, session.begin():
        _, _, host = await _group_of_guest(session, guest_id)
        cart = await lock_cart(session, host.id)
        guest, group, host = await _group_of_guest(session, guest_id)  # as it is, now we have it
        theirs = await session.execute(
            select(GroupShare.dish_id, GroupShare.quantity).where(GroupShare.guest_id == guest_id)
        )
        mine = {dish: many for dish, many in theirs}
        more = quantity - mine.get(dish_id, 0)
        if more > 0 and dish_id not in mine and len(mine) >= MOST_DISHES:
            raise AppError("GROUP_LIMIT", f"You can add {MOST_DISHES} different dishes at most.")
        if more:
            guest.done = False  # they went on choosing
            there_are = await session.scalar(
                select(func.coalesce(func.sum(CartItem.quantity), 0)).where(
                    CartItem.cart_id == cart.id, CartItem.dish_id == dish_id
                )
            )
            change = CartChange.model_construct(
                dish_id=dish_id, quantity=there_are + more, mode="set", replace_dish_id=None
            )
            # Less: their share first, or the cart would take the difference from someone else.
            if more < 0:
                await shares.write(session, cart.id, guest_id, dish_id, quantity)
            await _change(session, host, cart, change, enforce_hours)
            if more > 0:
                await shares.write(session, cart.id, guest_id, dish_id, quantity)
        return await _guest_view(session, guest, group, host)


async def say_done(sessions: Sessions, guest_id: int, done: bool) -> GuestView:
    """Tell the host that this guest has chosen, or not yet after all. The cart stays as it is, and
    so does a bill that the host is looking at."""
    async with sessions() as session, session.begin():
        _, _, host = await _group_of_guest(session, guest_id)
        await lock_cart(session, host.id)
        guest, group, host = await _group_of_guest(session, guest_id)
        guest.done = done
        await session.flush()
        return await _guest_view(session, guest, group, host)


async def _change(
    session: AsyncSession, host: User, cart: Cart, change: CartChange, enforce_hours: bool
) -> None:
    """The host's own rules and limit decide. Only the words are different."""
    try:
        await apply_change(
            session,
            host,
            cart,
            change,
            enforce_hours=enforce_hours,
            hold_to_limit=True,
            less_is_fine=True,
        )
    except AppError as error:
        if error.code in AS_IT_IS:
            raise
        code, message = REFUSALS.get(error.code, ("NOT_FOR_GROUP", "That dish can't be added."))
        raise AppError(code, message) from None
