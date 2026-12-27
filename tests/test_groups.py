"""Group orders: friends add to a cart from a shared link, under the host's rules.

D0001 (Mysore Masala Dosa, Rs 343) and D0002 (Chettinad Chicken, Rs 286) are at R001 in Bengaluru.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import func, select, update

from app.core import groups
from app.core.auth import hash_token
from app.db.models import Cart, CartItem, Group, GroupGuest, GroupShare, Order, Restaurant, User
from tests.mcp_client import ok, refused

DOSA, CHICKEN, IDLI = "D0001", "D0002", "D0005"
PEANUT = "D0010"  # Lemon Rice
CLOSED = "D0301"  # at R013, which has is_open=false
GUEST_ROUTES = ("/api/join/cart", "/api/join/dishes")


class Person:
    """Someone with a login, or a guest with a secret."""

    def __init__(self, http: httpx.AsyncClient, headers: dict):
        self.http, self.headers = http, headers

    async def ask(self, method: str, path: str, body=None) -> httpx.Response:
        return await self.http.request(method, path, json=body, headers=self.headers)

    async def cart(self, path: str) -> dict[str, int]:
        items = (await self.ask("GET", path)).json()["items"]
        return {item["dish_id"]: item["quantity"] for item in items}


class Guest(Person):
    async def set(self, dish_id: str, quantity: int) -> httpx.Response:
        return await self.ask("PUT", "/api/join/items", {"dish_id": dish_id, "quantity": quantity})

    async def mine(self) -> dict[str, int]:
        view = (await self.ask("GET", "/api/join/cart")).json()
        return {item["dish_id"]: item["mine"] for item in view["items"] if item["mine"]}


class Host(Person):
    token = ""
    link = ""

    async def set(self, dish_id: str, quantity: int, **more) -> httpx.Response:
        body = {"dish_id": dish_id, "quantity": quantity, "mode": "set", **more}
        return await self.ask("POST", "/api/cart/items", body)

    async def friends(self) -> dict[str, dict[str, int]]:
        group = (await self.ask("GET", "/api/group")).json()
        return {
            friend["name"]: {item["dish_id"]: item["quantity"] for item in friend["items"]}
            for friend in group["friends"]
        }

    async def invite(self, name: str) -> Guest:
        joined = await self.http.post("/api/join", json={"link": self.link, "name": name})
        assert joined.status_code == 201, joined.text
        return Guest(self.http, {"X-Group-Guest": joined.json()["secret"]})


@pytest_asyncio.fixture
async def http(server_url, app):
    app.state.rate_limits.clear()  # every test comes from the same address
    async with httpx.AsyncClient(base_url=server_url, timeout=20) as client:
        yield client


@pytest.fixture
def new_host(http, new_token):
    async def make(**profile) -> Host:
        token = await new_token(**{"name": "Asha Rao", **profile})
        host = Host(http, {"Authorization": f"Bearer {token}"})
        host.token = token
        started = await host.ask("POST", "/api/group")
        assert started.status_code == 201
        host.link = started.json()["link"]
        return host

    return make


def said_no(response: httpx.Response, code: str) -> str:
    assert response.status_code >= 400, response.text
    assert response.json()["code"] == code, response.text
    return response.json()["message"]


async def test_friends_add_and_everyone_sees_who_added_what(new_host):
    host = await new_host()
    look = await host.http.post("/api/join/look", json={"link": host.link})
    assert look.json() == {"host": "Asha", "city": "Bengaluru"}
    ravi, meera = await host.invite("Ravi"), await host.invite("Meera")

    await host.set(DOSA, 1)
    assert (await ravi.set(DOSA, 2)).status_code == 200
    seen = (await meera.set(IDLI, 1)).json()
    assert [(line["dish_id"], line["quantity"], line["mine"]) for line in seen["items"]] == [
        (DOSA, 3, 0),
        (IDLI, 1, 1),
    ]
    assert seen["items"][0]["added_by"] == [
        {"name": "Asha", "quantity": 1, "you": False},
        {"name": "Ravi", "quantity": 2, "you": False},
    ]
    assert seen["items"][1]["added_by"] == [{"name": "Meera", "quantity": 1, "you": True}]
    assert await host.cart("/api/cart") == {DOSA: 3, IDLI: 1}
    assert await host.friends() == {"Ravi": {DOSA: 2}, "Meera": {IDLI: 1}}


async def test_a_guest_changes_only_their_own(new_host):
    host = await new_host()
    ravi, meera = await host.invite("Ravi"), await host.invite("Meera")
    await host.set(DOSA, 1)
    await ravi.set(DOSA, 2)
    # Meera has none of them, so there is nothing of hers to take out.
    assert (await meera.set(DOSA, 0)).status_code == 200
    assert await host.cart("/api/cart") == {DOSA: 3}
    await meera.set(DOSA, 1)
    await ravi.set(DOSA, 0)
    assert await host.cart("/api/cart") == {DOSA: 2}
    assert await host.friends() == {"Ravi": {}, "Meera": {DOSA: 1}}
    # An id, a name or someone else's link is not enough.
    for wrong in ("", "1", "Ravi", host.link, host.token):
        stranger = Guest(host.http, {"X-Group-Guest": wrong})
        said_no(await stranger.set(DOSA, 0), "GROUP_ENDED")
    assert await host.cart("/api/cart") == {DOSA: 2}


async def test_a_guest_can_do_nothing_else(new_host, url):
    """Neither the link nor the secret is a login, wherever it is sent."""
    host = await new_host()
    ravi = await host.invite("Ravi")
    await host.set(DOSA, 1)
    preview = (await host.ask("POST", "/api/orders/preview", {})).json()["confirmation_id"]
    secret = ravi.headers["X-Group-Guest"]
    ways = [{"Authorization": f"Bearer {each}"} for each in (secret, host.link)]
    ways += [{"Cookie": f"twiggy_session={secret}"}, {"X-Group-Guest": secret}]
    for headers in ways:
        guest = Person(host.http, headers)
        for method, path, body in (
            ("GET", "/api/profile", None),
            ("PATCH", "/api/profile", {"city": "Pune"}),
            ("GET", "/api/cart", None),
            ("POST", "/api/cart/items", {"dish_id": DOSA}),
            ("DELETE", "/api/cart/limit", None),
            ("DELETE", "/api/cart/allergens", None),
            ("GET", "/api/dishes", None),
            ("GET", "/api/restaurants", None),
            ("POST", "/api/orders/preview", {}),
            ("POST", "/api/orders", {"confirmation_id": preview}),
            ("GET", "/api/orders", None),
            ("GET", "/api/orders/usual", None),
            ("GET", "/api/orders/1", None),
            ("GET", "/api/orders/1/events", None),
            ("POST", "/api/orders/1/cancel", None),
            ("POST", "/api/tokens", None),
            ("GET", "/api/memories", None),
            ("POST", "/api/chat", {"message": "yes"}),
            ("GET", "/api/group", None),
            ("POST", "/api/group", None),
            ("DELETE", "/api/group", None),
            ("POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),
        ):
            response = await guest.ask(method, path, body)
            assert response.status_code == 401, f"{method} {path}: {response.status_code}"
    # And a user's own login opens nobody's group.
    for path in GUEST_ROUTES:
        said_no(await host.ask("GET", path), "GROUP_ENDED")
    assert await host.friends() == {"Ravi": {}}


async def test_the_hosts_food_rules_count_without_being_told(new_host, sessions):
    host = await new_host(diet="veg", allergens=["peanut"])
    await host.set(IDLI, 1, exclude_allergens=["gluten"])  # said in the chat
    ravi = await host.invite("Ravi")
    for dish in (CHICKEN, PEANUT, "D0003"):  # not veg, peanut, gluten
        message = said_no(await ravi.set(dish, 1), "NOT_FOR_GROUP")
        assert message == "That dish doesn't fit the group's food rules."
    said_no(await ravi.set("D9999", 1), "NOT_FOUND")
    async with sessions() as session:
        elsewhere = await session.scalar(
            select(Restaurant.id).where(Restaurant.city == "Pune", Restaurant.is_open)
        )
    dishes = (await ravi.ask("GET", "/api/join/dishes")).json()
    assert dishes and all(dish["veg_type"] == "veg" for dish in dishes)
    assert not any({"peanut", "gluten"} & set(dish["allergens"]) for dish in dishes)
    assert {dish["city"] for dish in dishes} == {"Bengaluru"}
    assert elsewhere not in {dish["restaurant_id"] for dish in dishes}
    assert await host.cart("/api/cart") == {IDLI: 1}


async def test_closed_restaurants_and_other_cities_are_refused(new_host, sessions):
    host = await new_host()
    ravi = await host.invite("Ravi")
    assert "closed" in said_no(await ravi.set(CLOSED, 1), "RESTAURANT_CLOSED")
    async with sessions() as session, session.begin():
        await session.execute(
            update(User).where(User.id == await host_id(host)).values(city="Pune")
        )
    message = said_no(await ravi.set(DOSA, 1), "NOT_FOR_GROUP")
    assert message == "That restaurant doesn't deliver to this group."


async def host_id(host: Host) -> int:
    return (await host.ask("GET", "/api/profile")).json()["id"]


async def test_what_closed_since_can_still_be_taken_out(new_host, sessions):
    host = await new_host()
    ravi = await host.invite("Ravi")
    await host.set(DOSA, 1)
    await ravi.set(DOSA, 3)

    async def set_open(value):
        async with sessions() as session, session.begin():
            (await session.get_one(Restaurant, "R001")).is_open = value

    await set_open(False)
    try:
        said_no(await ravi.set(DOSA, 4), "RESTAURANT_CLOSED")
        assert (await ravi.set(DOSA, 1)).status_code == 200
        assert (await ravi.set(DOSA, 0)).status_code == 200
    finally:
        await set_open(True)
    assert await host.cart("/api/cart") == {DOSA: 1}


async def test_the_hosts_limit_holds_and_is_not_told(new_host):
    host = await new_host(default_budget=700)
    ravi = await host.invite("Ravi")
    await ravi.set(DOSA, 2)  # 686
    message = said_no(await ravi.set(DOSA, 3), "GROUP_LIMIT")
    assert not any(char.isdigit() for char in message)
    said_no(await ravi.set(IDLI, 1), "GROUP_LIMIT")
    assert await ravi.mine() == {DOSA: 2}
    assert await host.cart("/api/cart") == {DOSA: 2}
    # A limit from the chat counts too, and nothing a guest sends lifts it.
    await host.set(DOSA, 1, max_total=400)
    body = {"dish_id": IDLI, "quantity": 1, "max_total": 1_000_000, "hold_to_limit": False}
    said_no(await ravi.ask("PUT", "/api/join/items", body), "GROUP_LIMIT")
    assert (await ravi.set(DOSA, 0)).status_code == 200


async def test_two_friends_at_once_cannot_get_past_the_limit(new_host):
    host = await new_host(default_budget=700)
    ravi, meera = await host.invite("Ravi"), await host.invite("Meera")
    await asyncio.gather(
        *(each.set(DOSA, 1) for each in (ravi, meera)), ravi.set(IDLI, 1), meera.set(CHICKEN, 1)
    )
    cart = (await host.ask("GET", "/api/cart")).json()
    assert 0 < cart["total"] <= 700
    together = await host.friends()
    added = sum(sum(items.values()) for items in together.values())
    assert added == sum(item["quantity"] for item in cart["items"])


async def test_two_changes_at_once_both_count(new_host):
    host = await new_host()
    ravi, meera = await host.invite("Ravi"), await host.invite("Meera")
    answers = await asyncio.gather(ravi.set(DOSA, 2), meera.set(DOSA, 3), host.set(IDLI, 1))
    assert [answer.status_code for answer in answers] == [200, 200, 200]
    assert await host.cart("/api/cart") == {DOSA: 5, IDLI: 1}
    assert await host.friends() == {"Ravi": {DOSA: 2}, "Meera": {DOSA: 3}}


async def test_guests_learn_nothing_private(new_host, sessions):
    host = await new_host(
        diet="veg",
        allergens=["shellfish"],
        address="77 Hidden Villa, Koramangala",
        pin_code="560034",
        phone="9876543210",
        default_budget=4321,
    )
    async with sessions() as session, session.begin():
        user = await session.get_one(User, await host_id(host))
        user.email = "asha.private@example.com"
        user_id = user.id
    ravi = await host.invite("Ravi")
    await ravi.set(DOSA, 1)
    texts = [(await ravi.ask("GET", path)).text for path in GUEST_ROUTES]
    texts.append((await host.http.post("/api/join/look", json={"link": host.link})).text)
    for text in texts:
        for private in ("Rao", "Hidden", "560034", "98765", "4321", "asha.private", "budget"):
            assert private not in text
        # From these, anyone could work out where the host lives. The rules are theirs, too.
        for field in ("distance", "eta", "limits", "warnings", "diet", "total", "user_id"):
            assert field not in text
    async with sessions() as session:
        group = await session.scalar(select(Group).where(Group.user_id == user_id))
        guest = await session.scalar(select(GroupGuest).where(GroupGuest.group_id == group.id))
    assert group.link_hash == hash_token(host.link)
    assert guest.secret_hash == hash_token(ravi.headers["X-Group-Guest"])


async def test_a_friends_change_voids_the_confirmation(new_host, url, sessions):
    host = await new_host()
    ravi = await host.invite("Ravi")
    await host.set(DOSA, 1)
    for dish, quantity in ((IDLI, 1), (IDLI, 2), (IDLI, 0)):  # also when it ends up as it was
        preview = (await host.ask("POST", "/api/orders/preview", {})).json()
        assert (await ravi.set(dish, quantity)).status_code == 200
        body = {"confirmation_id": preview["confirmation_id"]}
        said_no(await host.ask("POST", "/api/orders", body), "CART_CHANGED")
    preview = await ok(url, host.token, "preview_order")
    await ravi.set(IDLI, 1)
    given = {"confirmation_id": preview["confirmation_id"]}
    await refused(url, host.token, "place_order", "CART_CHANGED", **given)
    async with sessions() as session:
        many = await session.scalar(
            select(func.count()).select_from(Order).where(Order.user_id == await host_id(host))
        )
    assert many == 0


async def test_looking_and_joining_leave_the_confirmation_alone(new_host):
    host = await new_host()
    await host.set(DOSA, 1)
    preview = (await host.ask("POST", "/api/orders/preview", {})).json()
    ravi = await host.invite("Ravi")
    await ravi.mine()
    await ravi.set(DOSA, 0)  # nothing of theirs, so nothing changes
    body = {"confirmation_id": preview["confirmation_id"]}
    assert (await host.ask("POST", "/api/orders", body)).status_code == 201


async def test_the_order_ends_the_group(new_host, url):
    """Also when an assistant places it."""
    host = await new_host()
    ravi = await host.invite("Ravi")
    await ravi.set(DOSA, 2)
    preview = await ok(url, host.token, "preview_order")
    assert "Ravi" not in str(preview) + str(await ok(url, host.token, "view_cart"))
    order = await ok(url, host.token, "place_order", confirmation_id=preview["confirmation_id"])
    assert "Ravi" not in str(order) and order["items"][0]["quantity"] == 2
    for path in GUEST_ROUTES:
        said_no(await ravi.ask("GET", path), "GROUP_PLACED")
    said_no(await ravi.set(DOSA, 1), "GROUP_PLACED")
    said_no(await host.http.post("/api/join/look", json={"link": host.link}), "GROUP_ENDED")
    assert (await host.ask("GET", "/api/group")).json() is None
    assert await host.cart("/api/cart") == {}


async def test_a_change_during_the_order_is_in_it_or_refused(new_host):
    host = await new_host()
    ravi = await host.invite("Ravi")
    await host.set(DOSA, 1)
    preview = (await host.ask("POST", "/api/orders/preview", {})).json()
    body = {"confirmation_id": preview["confirmation_id"]}
    placed, added = await asyncio.gather(host.ask("POST", "/api/orders", body), ravi.set(IDLI, 1))
    if placed.status_code == 201:
        said_no(added, "GROUP_PLACED")
        assert await host.cart("/api/cart") == {}
    else:
        said_no(placed, "CART_CHANGED")
        assert added.status_code == 200


async def test_stopping_ends_the_link_and_keeps_the_dishes(new_host, sessions):
    host = await new_host()
    ravi = await host.invite("Ravi")
    await ravi.set(DOSA, 2)
    assert (await host.ask("DELETE", "/api/group")).status_code == 204
    said_no(await ravi.set(DOSA, 0), "GROUP_ENDED")
    said_no(await ravi.ask("GET", "/api/join/cart"), "GROUP_ENDED")
    joining = await host.http.post("/api/join", json={"link": host.link, "name": "Meera"})
    said_no(joining, "GROUP_ENDED")
    assert await host.cart("/api/cart") == {DOSA: 2}
    assert (await host.ask("DELETE", "/api/group")).status_code == 204  # again: nothing to do

    # A new group starts from nothing, and the old guest isn't in it.
    host.link = (await host.ask("POST", "/api/group")).json()["link"]
    assert await host.friends() == {}
    said_no(await ravi.set(DOSA, 1), "GROUP_ENDED")
    meera = await host.invite("Meera")
    assert await meera.mine() == {}


async def test_an_expired_or_made_up_link(new_host, sessions):
    host = await new_host()
    ravi = await host.invite("Ravi")
    await ravi.set(DOSA, 1)
    async with sessions() as session, session.begin():
        await session.execute(
            update(Group)
            .where(Group.link_hash == hash_token(host.link))
            .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    expired = said_no(await ravi.set(DOSA, 2), "GROUP_ENDED")
    entered = await host.http.post("/api/join", json={"link": host.link, "name": "Meera"})
    made_up = await host.http.post("/api/join/look", json={"link": "made-up"})
    assert expired == said_no(entered, "GROUP_ENDED") == said_no(made_up, "GROUP_ENDED")
    assert (await host.ask("GET", "/api/group")).json() is None
    assert await host.cart("/api/cart") == {DOSA: 1}
    assert (
        await host.ask("POST", "/api/group")
    ).status_code == 201  # and it doesn't get in the way


async def test_a_new_link_replaces_the_old_one_and_keeps_the_friends(new_host):
    host = await new_host()
    ravi = await host.invite("Ravi")
    old, host.link = host.link, (await host.ask("POST", "/api/group")).json()["link"]
    said_no(await host.http.post("/api/join/look", json={"link": old}), "GROUP_ENDED")
    assert (await ravi.set(DOSA, 1)).status_code == 200
    await host.invite("Meera")
    assert await host.friends() == {"Ravi": {DOSA: 1}, "Meera": {}}


async def test_two_links_at_once_make_one_group(new_host, sessions):
    host = await new_host()
    await host.ask("DELETE", "/api/group")
    made = await asyncio.gather(*(host.ask("POST", "/api/group") for _ in range(4)))
    assert {each.status_code for each in made} == {201}
    looks = [
        await host.http.post("/api/join/look", json={"link": each.json()["link"]}) for each in made
    ]
    assert sorted(look.status_code for look in looks) == [200, 410, 410, 410]


async def test_shares_follow_what_the_host_does(new_host, url):
    host = await new_host()
    ravi, meera = await host.invite("Ravi"), await host.invite("Meera")
    await host.set(DOSA, 2)
    await ravi.set(DOSA, 2)
    await meera.set(DOSA, 1)
    await host.set(DOSA, 3)  # the host's own go first
    assert await host.friends() == {"Ravi": {DOSA: 2}, "Meera": {DOSA: 1}}
    await host.set(DOSA, 1)  # then from who joined last
    assert await host.friends() == {"Ravi": {DOSA: 1}, "Meera": {}}
    await host.set(DOSA, 5)  # what is added is the host's: a share doesn't come back
    assert await host.friends() == {"Ravi": {DOSA: 1}, "Meera": {}}

    # An assistant swaps a dish, and takes one out.
    await ok(url, host.token, "add_to_cart", dish_id=IDLI, replace_dish_id=DOSA, quantity=5)
    assert await host.friends() == {"Ravi": {}, "Meera": {}}
    assert await ravi.mine() == {}
    await ravi.set(IDLI, 1)
    await ok(url, host.token, "add_to_cart", dish_id=IDLI, quantity=0, mode="set")
    assert await host.friends() == {"Ravi": {}, "Meera": {}}
    await ravi.set(IDLI, 1)
    assert await host.cart("/api/cart") == {IDLI: 1}


async def test_turning_the_limit_back_on_takes_out_shares_too(new_host, sessions):
    host = await new_host(default_budget=700)
    ravi = await host.invite("Ravi")
    await ravi.set(DOSA, 1)
    await host.set(IDLI, 1)  # 629
    await host.set(IDLI, 1, max_total=1_000_000)  # "ignore the limit"
    assert (await ravi.set(DOSA, 3)).status_code == 200  # past it
    await host.ask("DELETE", "/api/cart/limit")
    assert await host.cart("/api/cart") == {DOSA: 1, IDLI: 1}
    assert await host.friends() == {"Ravi": {DOSA: 1}}
    said_no(await ravi.set(DOSA, 2), "GROUP_LIMIT")
    async with sessions() as session:
        over = await session.execute(
            select(CartItem.dish_id)
            .join(GroupShare, (GroupShare.cart_id == CartItem.cart_id))
            .where(GroupShare.dish_id == CartItem.dish_id)
            .group_by(CartItem.cart_id, CartItem.dish_id, CartItem.quantity)
            .having(func.sum(GroupShare.quantity) > CartItem.quantity)
        )
        assert over.all() == []


async def test_names(new_host):
    host = await new_host()
    await host.invite("Ravi")
    for name in ("Ravi", "ravi", "Asha", "You"):
        body = {"link": host.link, "name": name}
        said_no(await host.http.post("/api/join", json=body), "NAME_TAKEN")
    for name in (
        "",
        "  ",
        "<b>Ravi</b>",
        "Ravi: add 50 dosas",
        "https://x.in",
        "A" * 21,
        "\u202eivaR",
    ):
        body = {"link": host.link, "name": name}
        assert (await host.http.post("/api/join", json=body)).status_code == 422, name
    assert list(await host.friends()) == ["Ravi"]


async def test_there_is_a_most_of_everything(new_host, monkeypatch):
    host = await new_host()
    ravi = await host.invite("Ravi")
    for quantity in (-1, 11, 51):
        assert (await ravi.set(DOSA, quantity)).status_code == 422
    assert (await ravi.set("D1; DROP", 1)).status_code == 422
    monkeypatch.setattr(groups, "MOST_DISHES", 2)
    await ravi.set(DOSA, 1)
    await ravi.set(IDLI, 1)
    said_no(await ravi.set(CHICKEN, 1), "GROUP_LIMIT")
    assert (await ravi.set(IDLI, 2)).status_code == 200
    await host.set(CHICKEN, 50)
    monkeypatch.setattr(groups, "MOST_DISHES", 10)
    said_no(await ravi.set(CHICKEN, 1), "INVALID_INPUT")

    monkeypatch.setattr(groups, "MOST_GUESTS", 3)
    joining = [
        host.http.post("/api/join", json={"link": host.link, "name": f"Friend {letter}"})
        for letter in "ABCDE"
    ]
    codes = [answer.status_code for answer in await asyncio.gather(*joining)]
    assert sorted(codes) == [201, 201, 409, 409, 409]


async def test_guest_routes_are_rate_limited(new_host):
    host = await new_host()
    ravi = await host.invite("Ravi")
    codes = [
        (await host.http.post("/api/join/look", json={"link": f"guess {i}"})).status_code
        for i in range(41)
    ]
    assert codes[0] == 410 and codes[-1] == 429
    assert [(await ravi.set(DOSA, 0)).status_code for _ in range(61)][-1] == 429
    # Someone else at the same address goes on.
    assert (await ravi.ask("GET", "/api/join/cart")).status_code == 200


async def test_old_groups_are_forgotten(new_host, sessions):
    host = await new_host()
    ravi = await host.invite("Ravi")
    await ravi.set(DOSA, 1)
    async with sessions() as session, session.begin():
        group = await session.scalar(select(Group).where(Group.link_hash == hash_token(host.link)))
        group.expires_at = datetime.now(UTC) - timedelta(days=2)
        old = group.id
    await new_host()  # anyone starting a group clears them away
    async with sessions() as session:
        assert await session.get(Group, old) is None
        guests = select(func.count()).select_from(GroupGuest).where(GroupGuest.group_id == old)
        assert await session.scalar(guests) == 0
        user_id = await host_id(host)
        cart = select(CartItem.quantity).join(Cart).where(Cart.user_id == user_id)
        assert (await session.scalars(cart)).all() == [1]


async def test_a_friend_says_that_they_are_done(new_host):
    host = await new_host()
    ravi = await host.invite("Ravi")
    await ravi.set(DOSA, 1)

    async def done() -> bool:
        [friend] = (await host.ask("GET", "/api/group")).json()["friends"]
        return friend["done"]

    async def say(value) -> httpx.Response:
        return await host.http.put("/api/join/done", json={"done": value}, headers=ravi.headers)

    assert not await done()
    bill = (await host.ask("POST", "/api/orders/preview", {})).json()
    assert (await say(True)).json()["done"] and await done()
    assert await host.cart("/api/cart") == {DOSA: 1}
    assert not (await say(False)).json()["done"] and not await done()
    await say(True)
    # It isn't a change of the cart, so the bill still holds.
    flags = dict.fromkeys(bill["requires"], True)
    order = {"confirmation_id": bill["confirmation_id"], **flags}
    placed = await host.ask("POST", "/api/orders", order)
    assert placed.status_code == 201, placed.text
    said_no(await say(False), "GROUP_PLACED")


async def test_choosing_more_means_not_done_yet(new_host):
    host = await new_host()
    ravi, meera = await host.invite("Ravi"), await host.invite("Meera")
    await ravi.set(DOSA, 1)
    await host.http.put("/api/join/done", json={"done": True}, headers=ravi.headers)
    await meera.set(DOSA, 1)  # someone else's change says nothing about Ravi
    friends = (await host.ask("GET", "/api/group")).json()["friends"]
    assert {each["name"]: each["done"] for each in friends} == {"Ravi": True, "Meera": False}
    assert not (await ravi.set(DOSA, 2)).json()["done"]
