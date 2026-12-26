"""Opening hours, with the setting as it is live. The clock is ours, so that the tests don't depend
on the time of day. Most restaurants keep 10:00 to 23:00, and a few 18:00 to 02:00."""

import re
from datetime import datetime

import httpx
import pytest
import pytest_asyncio

from app.config import Settings
from app.core import catalog, rules
from app.main import create_app
from tests.conftest import TEST_DATABASE_URL, running
from tests.mcp_client import ok, refused
from tests.test_genie import RESTAURANTS, Chat, FakeModel, dish

DOSA = dish(max_price=400)
PLACE = RESTAURANTS[DOSA["restaurant_id"]]["name"]
CLOSED = f"{PLACE} is closed until 10 am."
NOBODY = "No restaurant in Bengaluru is open right now. The first one opens at 10 am."


@pytest.fixture
def clock(monkeypatch):
    """Sets the time in India: clock("03:00")."""

    class OurClock(datetime):
        time_in_india = "12:00"

        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(f"2026-12-28T{cls.time_in_india}:00+05:30").astimezone(tz)

    monkeypatch.setattr(rules, "datetime", OurClock)
    monkeypatch.setattr(catalog, "datetime", OurClock)
    return lambda time: setattr(OurClock, "time_in_india", time)


@pytest_asyncio.fixture(scope="module")
async def live(sessions):
    """A server that says nothing about opening hours in its settings, like a new one would."""
    settings = Settings(_env_file=None, database_url=TEST_DATABASE_URL, gemini_api_key=None)
    model = FakeModel()
    app = create_app(settings, model=model)
    async with running(app) as base:
        yield app, base, model


@pytest.fixture
def new_chat(live, new_token):
    async def make(**profile):
        app, base, model = live
        return Chat(app, base, model, await new_token(**profile))

    return make


@pytest.fixture
def mcp(live):
    return f"{live[1]}/mcp"


def test_hours_count_unless_they_are_switched_off(monkeypatch):
    monkeypatch.delenv("ENFORCE_HOURS", raising=False)
    assert Settings(_env_file=None).enforce_hours is True
    monkeypatch.setenv("ENFORCE_HOURS", "false")
    assert Settings(_env_file=None).enforce_hours is False


async def test_nothing_can_be_ordered_at_night(mcp, new_token, clock):
    token = await new_token()
    clock("03:00")
    found = await ok(mcp, token, "search_restaurants", query="dosa")
    assert found["restaurants"] == found["instead"] == []
    assert found["reason"] == "closed" and found["note"] == NOBODY
    menu = await ok(mcp, token, "get_menu", restaurant_id=DOSA["restaurant_id"])
    assert menu["deliverable"] is False and menu["restaurant"]["is_open"] is False
    error = await refused(mcp, token, "add_to_cart", "RESTAURANT_CLOSED", dish_id=DOSA["id"])
    assert CLOSED in error

    clock("10:00")
    await ok(mcp, token, "add_to_cart", dish_id=DOSA["id"])


async def test_a_place_that_closes_before_the_yes_gets_no_order(mcp, new_token, live, clock):
    token = await new_token()
    clock("22:59")
    await ok(mcp, token, "add_to_cart", dish_id=DOSA["id"])
    preview = await ok(mcp, token, "preview_order")
    yes = {"confirmation_id": preview["confirmation_id"]}
    clock("23:00")
    await refused(mcp, token, "place_order", "RESTAURANT_CLOSED", **yes)
    assert CLOSED in await refused(mcp, token, "preview_order", "RESTAURANT_CLOSED")
    [warning] = (await ok(mcp, token, "view_cart"))["warnings"]
    assert CLOSED in warning
    async with httpx.AsyncClient(base_url=live[1]) as api:
        api.headers["Authorization"] = f"Bearer {token}"
        assert (await api.get("/api/orders")).json() == []
        assert (await api.get("/api/dishes")).json() == []
        more = {"dish_id": DOSA["id"], "quantity": 2}
        assert (await api.post("/api/cart/items", json=more)).json()["code"] == "RESTAURANT_CLOSED"

    clock("12:00")  # the refusals used nothing up
    assert (await ok(mcp, token, "place_order", **yes))["status"] == "PLACED"


async def test_after_eleven_only_the_late_places_are_open(mcp, new_token, clock):
    token = await new_token(city="Chennai")
    clock("23:30")
    found = await ok(mcp, token, "search_restaurants", limit=30)
    assert {RESTAURANTS[r["id"]]["open_hours"] for r in found["restaurants"]} == {"18:00-02:00"}


async def test_says_who_has_it_later(mcp, new_token, clock):
    """At 11:30 pm only four places in Mumbai are open, and none of them is Chinese."""
    token = await new_token(city="Mumbai")
    chinese = {
        r["name"]
        for r in RESTAURANTS.values()
        if r["city"] == "Mumbai" and r["cuisine"] == "Chinese" and r["is_open"]
    }
    clock("23:30")

    async def note(**search):
        found = await ok(mcp, token, "search_restaurants", **search)
        assert found["restaurants"] == [] and found["reason"] == "unavailable"
        return found["note"]

    first, name, rest = re.fullmatch(
        r"(.+?\.) (.+?)( has it.+)", await note(query="manchurian")
    ).groups()
    assert first == "There's no manchurian at any open restaurant in Mumbai."
    assert name in chinese and rest == " has it, and opens at 10 am."
    assert await note(cuisine="Chinese") == (
        "There's no Chinese restaurant open in Mumbai, only Biryani, Healthy, Seafood, "
        f"Street Food. {name} is one, and opens at 10 am."
    )
    # Not if it wouldn't suit them, and "open" would be wrong if nobody has it at any time.
    for limit in ({"exclude_allergens": ["soy"]}, {"max_price": 20}):
        text = await note(query="manchurian", **limit)
        assert text == "There's no manchurian at any open restaurant in Mumbai."
    assert await note(query="pizza") == "There's no pizza at any restaurant in Mumbai."

    # Part of the name is enough to say that a restaurant is closed.
    part = name.rsplit(" ", 1)[0]
    found = await ok(mcp, token, "search_restaurants", query=part)
    assert found["reason"] == "closed" and found["note"].startswith(part)
    assert found["note"].endswith(" is closed until 10 am.")


async def test_genie_says_when_restaurants_open(new_chat, clock):
    clock("03:00")
    chat = await new_chat()
    assert (await chat.send("hi"))[0] == NOBODY
    reply, _ = await chat.send("I love paneer")
    assert reply == f"I'll remember that you like paneer.\n\n{NOBODY}"
    order = {"intent": "order", "dishes": [DOSA["name"]]}
    assert (await chat.send(f"get me a {DOSA['name']}", order))[0] == NOBODY
    reply, events = await chat.send("restaurants")
    assert reply.startswith("Every restaurant here is closed right now:")
    assert reply.endswith("The first one opens at 10 am.")
    assert await chat.cart() == {}


async def test_genie_notices_that_a_place_has_closed_meanwhile(new_chat, clock):
    clock("22:50")
    chat = await new_chat()
    menu = {"intent": "menu", "restaurant": PLACE}
    reply, _ = await chat.send(f"menu of {PLACE}", menu)
    assert reply.startswith(f"{PLACE} has")
    clock("23:10")
    for message, wish in (("2", None), (f"menu of {PLACE}", menu), ("give me the menu", {})):
        reply, _ = await chat.send(message, {"intent": "menu"} | (wish or {}))
        assert "is closed until 10 am" in reply or reply == NOBODY, message
        assert "None minutes" not in reply
    assert await chat.cart() == {}


async def test_genie_does_not_order_from_a_place_that_has_closed(new_chat, clock):
    clock("22:50")
    chat = await new_chat()
    reply, _ = await chat.order_food(DOSA)
    assert reply.endswith("Reply yes to place the order.")
    clock("23:10")
    assert CLOSED in (await chat.send("yes"))[0]
    assert await chat.orders() == []
