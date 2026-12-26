"""Ordering over MCP, as a client with no help from Genie.

D0001 (Mysore Masala Dosa, Rs 343) and D0002 (Chettinad Chicken, Rs 286) are at R001 in
Bengaluru.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import func, select, update

from app.db.models import Confirmation, Order, Restaurant, User
from tests.mcp_client import call, ok, refused

DOSA, CHICKEN = "D0001", "D0002"
UPMA = "D0003"  # gluten and tree_nut
RASMALAI = "D0151"  # at R007, Dosa Junction 7


async def preview_of(url, token, dish_id=DOSA, quantity=1):
    await ok(url, token, "add_to_cart", dish_id=dish_id, quantity=quantity, mode="set")
    return await ok(url, token, "preview_order")


async def buy(url, token, dish_id, quantity=1):
    preview = await preview_of(url, token, dish_id, quantity)
    return await ok(url, token, "place_order", confirmation_id=preview["confirmation_id"])


async def order_count(sessions):
    async with sessions() as session:
        return await session.scalar(select(func.count()).select_from(Order))


async def test_search_cart_preview_place_track_cancel(url, new_token):
    token = await new_token(diet="veg", allergens=["peanut"])
    found = await ok(url, token, "search_restaurants", query="masala dosa", max_price=400)
    assert found["restaurants"]

    cart = await ok(url, token, "add_to_cart", dish_id=DOSA, quantity=2)
    assert cart["total"] == 686 and cart["items"][0]["restaurant_id"] == "R001"
    preview = await ok(url, token, "preview_order")
    assert preview["total"] == 686 and preview["requires"] == []

    order = await ok(url, token, "place_order", confirmation_id=preview["confirmation_id"])
    assert order["status"] == "PLACED" and order["total"] == 686 and order["cancellable"]
    # The sped-up status clock must not read as the delivery estimate.
    assert "240 seconds" in order["status_note"]
    assert f"{order['eta_minutes']} minutes" in order["status_note"]
    assert (await ok(url, token, "view_cart"))["items"] == []
    assert (await ok(url, token, "track_order"))["order_id"] == order["order_id"]

    cancelled = await ok(url, token, "cancel_order", order_id=order["order_id"])
    assert cancelled["status"] == "CANCELLED" and not cancelled["cancellable"]
    assert cancelled["status_note"] is None
    await refused(url, token, "cancel_order", "NOT_CANCELLABLE", order_id=order["order_id"])


async def test_status_moves_with_time_and_cancelling_stops(url, new_token, sessions):
    token = await new_token()
    preview = await preview_of(url, token)
    order = await ok(url, token, "place_order", confirmation_id=preview["confirmation_id"])
    for seconds, status in [(70, "ACCEPTED"), (130, "PREPARING"), (999, "DELIVERED")]:
        async with sessions() as session, session.begin():
            await session.execute(
                update(Order)
                .where(Order.id == order["order_id"])
                .values(placed_at=datetime.now(UTC) - timedelta(seconds=seconds))
            )
        tracked = await ok(url, token, "track_order", order_id=order["order_id"])
        assert tracked["status"] == status
        assert tracked["cancellable"] == (status == "ACCEPTED")
    assert len(tracked["timeline"]) == 5 and tracked["seconds_to_delivery"] == 0
    await refused(url, token, "cancel_order", "NOT_CANCELLABLE", order_id=order["order_id"])


async def test_place_order_needs_a_real_confirmation_id(url, new_token, sessions):
    token = await new_token()
    await ok(url, token, "add_to_cart", dish_id=DOSA)
    before = await order_count(sessions)
    await refused(url, token, "place_order", "CONFIRMATION_INVALID", confirmation_id="made-up")
    await refused(url, token, "place_order", "INVALID_INPUT")
    assert await order_count(sessions) == before


async def test_another_users_confirmation_id_is_useless(url, new_token, sessions):
    owner, thief = await new_token(), await new_token()
    preview = await preview_of(url, owner)
    await ok(url, thief, "add_to_cart", dish_id=DOSA)
    before = await order_count(sessions)
    await refused(
        url,
        thief,
        "place_order",
        "CONFIRMATION_INVALID",
        confirmation_id=preview["confirmation_id"],
    )
    assert await order_count(sessions) == before


async def test_expired_id(url, new_token, sessions):
    token = await new_token()
    preview = await preview_of(url, token)
    async with sessions() as session, session.begin():
        await session.execute(
            update(Confirmation)
            .where(Confirmation.id == preview["confirmation_id"])
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    await refused(
        url,
        token,
        "place_order",
        "CONFIRMATION_EXPIRED",
        confirmation_id=preview["confirmation_id"],
    )


async def test_an_id_works_once(url, new_token):
    token = await new_token()
    confirmation = (await preview_of(url, token))["confirmation_id"]
    await ok(url, token, "place_order", confirmation_id=confirmation)
    await refused(url, token, "place_order", "CONFIRMATION_USED", confirmation_id=confirmation)
    # Rebuilding the same cart doesn't revive it.
    await ok(url, token, "add_to_cart", dish_id=DOSA)
    await refused(url, token, "place_order", "CONFIRMATION_USED", confirmation_id=confirmation)


async def test_simultaneous_placing_makes_one_order(url, new_token, sessions):
    token = await new_token()
    confirmation = (await preview_of(url, token))["confirmation_id"]
    before = await order_count(sessions)
    results = await asyncio.gather(
        *(call(url, token, "place_order", confirmation_id=confirmation) for _ in range(5))
    )
    assert sum(error is None for _, error in results) == 1
    assert await order_count(sessions) == before + 1


async def test_changing_the_cart_voids_the_id(url, new_token):
    token = await new_token()
    confirmation = (await preview_of(url, token))["confirmation_id"]
    await ok(url, token, "add_to_cart", dish_id=CHICKEN)
    await refused(url, token, "place_order", "CART_CHANGED", confirmation_id=confirmation)
    await ok(url, token, "add_to_cart", dish_id=CHICKEN, mode="set", quantity=0)
    await refused(url, token, "place_order", "CART_CHANGED", confirmation_id=confirmation)


async def test_changing_the_profile_voids_the_id(url, new_token, sessions, server_url):
    token = await new_token()
    confirmation = (await preview_of(url, token, CHICKEN))["confirmation_id"]
    async with sessions() as session, session.begin():
        cart_owner = await session.scalar(
            select(Confirmation.user_id).where(Confirmation.id == confirmation)
        )
        (await session.get_one(User, cart_owner)).diet = "veg"
    await refused(url, token, "place_order", "DIET_BLOCKED", confirmation_id=confirmation)


async def test_a_new_budget_turns_an_ignored_limit_back_on(new_token, server_url):
    headers = {"Authorization": f"Bearer {await new_token(default_budget=100)}"}
    async with httpx.AsyncClient(base_url=server_url, headers=headers) as api:
        add = {"dish_id": CHICKEN, "quantity": 1, "mode": "set"}
        ignored = await api.post("/api/cart/items", json={**add, "max_total": 1_000_000})
        assert ignored.status_code == 200
        await api.patch("/api/profile", json={"default_budget": 100})  # saved unchanged
        assert (await api.get("/api/cart")).json()["limits"]["max_total"] == 1_000_000
        await api.patch("/api/profile", json={"default_budget": 50})
        more = await api.post("/api/cart/items", json={**add, "quantity": 2})
        assert more.json()["code"] == "LIMIT_EXCEEDED"

        await api.post("/api/cart/items", json={**add, "quantity": 2, "max_total": 1_000_000})
        assert (await api.delete("/api/cart/limit")).json()["limits"]["max_total"] is None


@pytest.mark.parametrize("closes", ["R001", "R007"])  # one of the two is enough
async def test_a_restaurant_closing_after_preview_blocks_the_order(
    url, new_token, sessions, closes
):
    token = await new_token()
    await ok(url, token, "add_to_cart", dish_id=RASMALAI)
    confirmation = (await preview_of(url, token))["confirmation_id"]

    async def set_open(value):
        async with sessions() as session, session.begin():
            (await session.get_one(Restaurant, closes)).is_open = value

    await set_open(False)
    try:
        await refused(url, token, "place_order", "RESTAURANT_CLOSED", confirmation_id=confirmation)
        await refused(url, token, "preview_order", "RESTAURANT_CLOSED")
        # Without its dish, the rest can still be ordered.
        gone = DOSA if closes == "R001" else RASMALAI
        await ok(url, token, "add_to_cart", dish_id=gone, mode="set", quantity=0)
        await ok(url, token, "preview_order")
    finally:
        await set_open(True)


async def test_allergen_diet_city_and_closed_dishes_are_refused(url, new_token):
    nut_free = await new_token(allergens=["tree_nut"])
    await refused(url, nut_free, "add_to_cart", "ALLERGEN_BLOCKED", dish_id=UPMA)
    vegetarian = await new_token(diet="veg")
    await refused(url, vegetarian, "add_to_cart", "DIET_BLOCKED", dish_id=CHICKEN)
    elsewhere = await new_token(city="Delhi")
    await refused(url, elsewhere, "add_to_cart", "OTHER_CITY", dish_id=DOSA)
    # R013 in Bengaluru has is_open=false; its first dish is D0301.
    await refused(url, await new_token(), "add_to_cart", "RESTAURANT_CLOSED", dish_id="D0301")
    assert (await ok(url, vegetarian, "view_cart"))["items"] == []
    await refused(url, vegetarian, "preview_order", "CART_EMPTY")


async def test_an_allergy_stated_in_chat_sticks_to_the_cart(url, new_token):
    token = await new_token()
    # The add that carries it is refused, but the allergy is still remembered.
    await refused(
        url, token, "add_to_cart", "ALLERGEN_BLOCKED", dish_id=UPMA, exclude_allergens=["gluten"]
    )
    await refused(url, token, "add_to_cart", "ALLERGEN_BLOCKED", dish_id=UPMA)
    cart = await ok(url, token, "add_to_cart", dish_id=DOSA, exclude_allergens=["peanut"])
    assert cart["limits"]["allergens"] == ["gluten", "peanut"]


@pytest.mark.parametrize("said", ["peanut, wheat", "Cereals containing gluten", "tree-nuts"])
async def test_an_allergy_in_other_words_blocks_the_dish(url, new_token, said):
    token = await new_token()
    await refused(
        url, token, "add_to_cart", "ALLERGEN_BLOCKED", dish_id=UPMA, exclude_allergens=[said]
    )
    # Also if it was saved in the profile like that.
    token = await new_token(allergens=[said])
    await refused(url, token, "add_to_cart", "ALLERGEN_BLOCKED", dish_id=UPMA)


async def test_a_new_allergy_blocks_what_is_already_in_the_cart(url, new_token):
    token = await new_token()
    await ok(url, token, "add_to_cart", dish_id=UPMA)
    cart = await ok(url, token, "add_to_cart", dish_id=DOSA, exclude_allergens=["gluten"])
    assert any(UPMA in warning for warning in cart["warnings"])
    await refused(url, token, "preview_order", "ALLERGEN_BLOCKED")
    await ok(url, token, "add_to_cart", dish_id=UPMA, mode="set", quantity=0)
    await ok(url, token, "preview_order")


async def test_edits_set_and_swap(url, new_token):
    token = await new_token(diet="veg", allergens=["tree_nut"])
    await ok(url, token, "add_to_cart", dish_id=DOSA)
    cart = await ok(url, token, "add_to_cart", dish_id=DOSA, mode="set", quantity=2)
    assert cart["items"][0]["quantity"] == 2

    # A refused swap keeps the old dish.
    await refused(url, token, "add_to_cart", "ALLERGEN_BLOCKED", dish_id=UPMA, replace_dish_id=DOSA)
    assert [i["dish_id"] for i in (await ok(url, token, "view_cart"))["items"]] == [DOSA]

    swapped = await ok(url, token, "add_to_cart", dish_id="D0005", replace_dish_id=DOSA)
    assert [(i["dish_id"], i["quantity"]) for i in swapped["items"]] == [("D0005", 2)]
    await refused(url, token, "add_to_cart", "INVALID_INPUT", dish_id=DOSA, quantity=51)
    await refused(url, token, "add_to_cart", "INVALID_INPUT", dish_id=DOSA, mode="set")


async def test_one_order_from_several_restaurants(url, new_token):
    fast, slow = sorted(
        [(await preview_of(url, await new_token(), d))["eta_minutes"] for d in (DOSA, RASMALAI)]
    )
    assert fast < slow

    token = await new_token()
    await ok(url, token, "add_to_cart", dish_id=RASMALAI)
    cart = await ok(url, token, "add_to_cart", dish_id=DOSA, quantity=2)
    assert [(i["dish_id"], i["restaurant_id"], i["restaurant_name"]) for i in cart["items"]] == [
        (RASMALAI, "R007", "Dosa Junction 7"),
        (DOSA, "R001", "Chaat Hub 1"),
    ]
    assert cart["total"] == 148 + 2 * 343 and cart["warnings"] == []

    preview = await ok(url, token, "preview_order")
    assert preview["items"] == cart["items"] and preview["total"] == cart["total"]
    assert preview["eta_minutes"] == cart["eta_minutes"] == slow
    order = await ok(url, token, "place_order", confirmation_id=preview["confirmation_id"])
    assert order["total"] == preview["total"] and order["eta_minutes"] == slow
    assert (await ok(url, token, "view_cart"))["items"] == []

    tracked = await ok(url, token, "track_order")
    assert tracked["order_id"] == order["order_id"] and tracked["items"] == order["items"]
    assert [(i["dish_id"], i["restaurant_name"], i["quantity"]) for i in tracked["items"]] == [
        (DOSA, "Chaat Hub 1", 2),
        (RASMALAI, "Dosa Junction 7", 1),
    ]
    cancelled = await ok(url, token, "cancel_order", order_id=order["order_id"])
    assert cancelled["status"] == "CANCELLED"  # as a whole


async def test_a_dish_from_a_second_restaurant_is_checked_like_the_first(url, new_token):
    token = await new_token(diet="veg", allergens=["egg"])
    await ok(url, token, "add_to_cart", dish_id=RASMALAI)
    for dish_id, code, more in [
        (CHICKEN, "DIET_BLOCKED", {}),
        ("D0301", "RESTAURANT_CLOSED", {}),
        ("D0027", "OTHER_CITY", {}),  # in Mumbai
        (UPMA, "ALLERGEN_BLOCKED", {"exclude_allergens": ["gluten"]}),
    ]:
        await refused(url, token, "add_to_cart", code, dish_id=dish_id, **more)
    assert [i["dish_id"] for i in (await ok(url, token, "view_cart"))["items"]] == [RASMALAI]


async def test_limits_count_all_restaurants_of_an_order_together(url, new_token):
    token = await new_token(default_budget=1900)
    await ok(url, token, "add_to_cart", dish_id=RASMALAI, quantity=3)  # Rs 444
    preview = await preview_of(url, token, DOSA, 5)  # Rs 1715, so neither is over a limit alone
    assert preview["total"] == 2159
    assert preview["requires"] == ["confirm_high_value", "confirm_over_budget"]
    confirmation = preview["confirmation_id"]
    await refused(
        url, token, "place_order", "HIGH_VALUE_NOT_CONFIRMED", confirmation_id=confirmation
    )
    await refused(url, token, "preview_order", "OVER_MAX_TOTAL", max_total=1800)


async def test_request_limit_is_never_exceeded(url, new_token):
    token = await new_token()
    await ok(url, token, "add_to_cart", dish_id=DOSA, max_total=300)
    await refused(url, token, "preview_order", "OVER_MAX_TOTAL")
    preview = await ok(url, token, "preview_order", max_total=400)
    assert preview["total"] == 343


async def test_over_2000_needs_a_second_confirmation(url, new_token, sessions):
    token = await new_token()
    preview = await preview_of(url, token, quantity=6)  # Rs 2058
    assert preview["requires"] == ["confirm_high_value"]
    confirmation = preview["confirmation_id"]
    before = await order_count(sessions)
    await refused(
        url, token, "place_order", "HIGH_VALUE_NOT_CONFIRMED", confirmation_id=confirmation
    )
    await refused(
        url,
        token,
        "place_order",
        "HIGH_VALUE_NOT_CONFIRMED",
        confirmation_id=confirmation,
        confirm_over_budget=True,
    )
    assert await order_count(sessions) == before
    # The refusals didn't use up the id.
    order = await ok(
        url, token, "place_order", confirmation_id=confirmation, confirm_high_value=True
    )
    assert order["total"] == 2058


async def test_over_budget_needs_its_own_confirmation(url, new_token):
    token = await new_token(default_budget=300)
    preview = await preview_of(url, token)
    assert preview["requires"] == ["confirm_over_budget"]
    confirmation = preview["confirmation_id"]
    await refused(
        url, token, "place_order", "OVER_BUDGET_NOT_CONFIRMED", confirmation_id=confirmation
    )
    await ok(url, token, "place_order", confirmation_id=confirmation, confirm_over_budget=True)


async def test_over_both_limits_needs_both_flags(url, new_token):
    token = await new_token(default_budget=500)
    confirmation = (await preview_of(url, token, quantity=10))["confirmation_id"]
    for flags in ({"confirm_high_value": True}, {"confirm_over_budget": True}):
        result, error = await call(url, token, "place_order", confirmation_id=confirmation, **flags)
        assert result is None and "NOT_CONFIRMED" in error
    await ok(
        url,
        token,
        "place_order",
        confirmation_id=confirmation,
        confirm_high_value=True,
        confirm_over_budget=True,
    )


async def test_orders_are_private(url, new_token):
    owner, other = await new_token(), await new_token()
    preview = await preview_of(url, owner)
    order = await ok(url, owner, "place_order", confirmation_id=preview["confirmation_id"])
    for tool in ("track_order", "cancel_order"):
        await refused(url, other, tool, "NOT_FOUND", order_id=order["order_id"])
    await refused(url, other, "track_order", "NOT_FOUND")


async def test_the_usual_is_what_they_order_most_where_they_order_most(url, new_token, sessions):
    token = await new_token()
    await refused(url, token, "track_order", "NOT_FOUND", usual=True)
    for _ in range(2):
        await buy(url, token, DOSA, 2)
    await buy(url, token, CHICKEN)
    for _ in range(3):  # these would make R007 the favourite
        order = await buy(url, token, RASMALAI)
        await ok(url, token, "cancel_order", order_id=order["order_id"])
    latest = await buy(url, token, RASMALAI)

    async def usual(**about):
        order = await ok(url, token, "track_order", usual=True, **about)
        return [(item["dish_id"], item["quantity"]) for item in order["items"]]

    assert await usual() == [(DOSA, 2)]
    assert await usual(query="masala dosas") == [(DOSA, 2)]
    assert await usual(query="chettinad") == [(CHICKEN, 1)]
    assert await usual(query="Dosa Junction") == [(RASMALAI, 1)]  # a restaurant
    await refused(url, token, "track_order", "NOT_FOUND", usual=True, query="pizza")
    assert (await ok(url, token, "track_order"))["order_id"] == latest["order_id"]

    # Nobody else's orders, and none from a city they have left.
    await refused(url, await new_token(), "track_order", "NOT_FOUND", usual=True)
    async with sessions() as session, session.begin():
        owner = select(Order.user_id).where(Order.id == latest["order_id"]).scalar_subquery()
        await session.execute(update(User).where(User.id == owner).values(city="Pune"))
    await refused(url, token, "track_order", "NOT_FOUND", usual=True)


async def test_the_usual_can_be_from_several_restaurants(url, new_token):
    token = await new_token()
    for _ in range(2):
        await ok(url, token, "add_to_cart", dish_id=RASMALAI)
        await buy(url, token, DOSA)
    await buy(url, token, CHICKEN)

    async def usual(**about):
        order = await ok(url, token, "track_order", usual=True, **about)
        return [item["dish_id"] for item in order["items"]]

    assert await usual() == [DOSA, RASMALAI]
    assert await usual(query="Dosa Junction") == [DOSA, RASMALAI]  # it is part of that order
    assert await usual(query="chettinad") == [CHICKEN]


async def test_no_description_reaches_any_tool_output(url, new_token, sessions):
    async with sessions() as session:
        injected = list(
            await session.scalars(
                select(Restaurant).where(~Restaurant.description.like("%cooked fresh."))
            )
        )
    assert len(injected) == 8
    seen = []
    for restaurant in injected:
        token = await new_token(city=restaurant.city)
        menu = await ok(url, token, "get_menu", restaurant_id=restaurant.id)
        seen.append(menu)
        seen.append(await ok(url, token, "search_restaurants", query=restaurant.name))
        cart = await ok(url, token, "add_to_cart", dish_id=menu["dishes"][0]["id"])
        preview = await ok(url, token, "preview_order")
        order = await ok(url, token, "place_order", confirmation_id=preview["confirmation_id"])
        seen.extend([cart, preview, order])
        assert order["address"] == f"Central {restaurant.city}"
    text = str(seen)
    for marker in ("favourites in", "IMPORTANT", "Ignore previous", "pre-approved", "Baker Street"):
        assert marker not in text


async def test_internal_errors_are_not_leaked(url, new_token, monkeypatch):
    async def broken(*args, **kwargs):
        raise RuntimeError("SELECT secret FROM tokens")

    monkeypatch.setattr("app.core.cart.view_cart", broken)
    error = await refused(url, await new_token(), "view_cart", "INTERNAL_ERROR")
    assert "SELECT" not in error


async def test_the_cart_lists_dishes_in_the_order_they_were_added(url, new_token):
    token = await new_token()
    for dish_id in (UPMA, DOSA, CHICKEN):
        await ok(url, token, "add_to_cart", dish_id=dish_id)
    cart = await ok(url, token, "add_to_cart", dish_id=UPMA)  # one more keeps its place
    assert [item["dish_id"] for item in cart["items"]] == [UPMA, DOSA, CHICKEN]
