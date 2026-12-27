"""Taking back what a chat leaves out, and the limit that is turned on again."""

import httpx
import pytest

from app.agent.wording import is_yes
from app.core import allowing, rules
from app.core.allowing import Allowed
from tests.test_genie import dish, dish_lists
from tests.test_genie import genie_server as genie_server
from tests.test_genie import new_chat as new_chat
from tests.test_genie_talk import names, no_model, shown_dishes

BOTH = ("dairy", "gluten")


@pytest.mark.parametrize(
    "message, back",
    [
        ("Dairy is fine again", ("dairy",)),
        ("dairy and gluten are ok now", BOTH),
        ("remove the option of no need gluten , and dairy products", BOTH),
        ("remove no gluten", ("gluten",)),
        ("please remove the no dairy and no gluten filter", BOTH),
        ("remove the gluten restriction", ("gluten",)),
        ("stop avoiding milk", ("dairy",)),
        ("don't avoid gluten, dairy", BOTH),
        ("no need to avoid dairy", ("dairy",)),
        ("i can eat gluten now", ("gluten",)),
        ("i need dairy products", ("dairy",)),
        ("it doesn't have to be gluten free", ("gluten",)),
        ("dairy chalega", ("dairy",)),
        ("remove all restrictions", BOTH),
        ("i can eat everything again", BOTH),
        # None of these take anything back
        ("no dairy is fine", None),
        ("no. gluten free", None),
        ("remove dairy", None),
        ("remove gluten and dairy", None),
        ("is dairy fine?", None),
        ("cheese is fine", None),  # which says nothing about milk
        ("dairy is not fine", None),
        ("dairy and almonds are fine", None),
        ("without dairy is fine", None),
        ("soy is fine", None),  # it wasn't left out
        ("anything is fine", None),
        ("butter chicken is fine", None),
        ("avoid dairy", None),
        ("show me dairy free food", None),
        ("dairy is fine, but no gluten", None),
    ],
)
def test_what_a_message_takes_back(message, back):
    assert allowing.read(message, BOTH, False) == (back and Allowed(back))
    assert not is_yes(message)


@pytest.mark.parametrize(
    "message",
    [
        "Not only veg",
        "remove the veg filter",
        "It doesn't have to be jain",
        "it doesn't have to be veg",
        "non veg is fine again",
    ],
)
def test_taking_back_a_diet(message):
    assert allowing.read(message, BOTH, True) == Allowed(diet=True)
    assert allowing.read(message, BOTH, False) is None


def test_names_that_restaurants_do_not_label():
    assert allowing.read("Sesame is fine again", ["sesame"], False) == Allowed(("sesame",))
    assert allowing.read("Tree nuts are fine again", ["tree_nut"], False) == Allowed(("tree_nut",))


def test_no_need_is_a_no():
    assert rules.mentioned_allergens("no need gluten , and dairy products") == ["dairy", "gluten"]
    assert rules.mentioned_allergens("i don't want soy") == ["soy"]


async def test_dairy_is_left_out_and_then_fine_again(new_chat, monkeypatch):
    chat = await new_chat()
    milky = dish(max_price=300, allergen="dairy")
    await chat.order_food(milky)
    reply, events = await no_model(chat, monkeypatch, "no need gluten , and dairy products")
    assert "it has dairy" in reply and await names(chat) == {}
    assert "cart is empty" not in reply and shown_dishes(events)
    assert events[-1]["avoid"] == ["dairy", "gluten"]
    assert (await chat.get("/api/cart"))["limits"]["allergens"] == ["dairy", "gluten"]

    reply, events = await no_model(chat, monkeypatch, "Dairy is fine again")
    assert reply.startswith("Okay, dishes with dairy can show up in this chat again.")
    assert events[-1]["avoid"] == ["gluten"]
    assert dish_lists(events)[0]["exclude_allergens"] == ["gluten"]
    assert (await chat.get("/api/cart"))["limits"]["allergens"] == ["gluten"]


async def test_the_profile_is_never_changed_by_the_chat(new_chat, monkeypatch):
    chat = await new_chat(allergens=["dairy"])
    reply, events = await no_model(chat, monkeypatch, "Dairy is fine again")
    assert reply.startswith("Your profile says no dairy, so I still leave that out.")
    assert not any("dairy" in d["allergens"] for d in shown_dishes(events))
    assert (await chat.get("/api/cart"))["limits"]["allergens"] == ["dairy"]


async def test_a_diet_of_the_chat_can_be_taken_back(new_chat, monkeypatch):
    chat = await new_chat()
    await no_model(chat, monkeypatch, "avoid non veg")
    reply, events = await no_model(chat, monkeypatch, "Not only veg")
    assert reply.startswith("Okay, it doesn't have to be vegetarian.")
    assert events[-1]["diet"] is None and shown_dishes(events)


async def test_taking_it_back_while_the_bill_waits_orders_nothing(new_chat, monkeypatch):
    chat = await new_chat()
    await no_model(chat, monkeypatch, "avoid soy")
    await chat.order_food(dish(max_price=300, without="soy"))
    await chat.send("checkout")
    reply, events = await no_model(chat, monkeypatch, "Soy is fine again")
    assert "Total Rs" in reply and events[-1]["awaiting_confirmation"] and not await chat.orders()


async def api_of(new_token, server_url, **profile):
    headers = {"Authorization": f"Bearer {await new_token(**profile)}"}
    return httpx.AsyncClient(base_url=server_url, headers=headers)


async def put(api, dish_id, quantity, **more):
    body = {"dish_id": dish_id, "quantity": quantity, "mode": "set", **more}
    return await api.post("/api/cart/items", json=body)


async def test_a_new_chat_clears_the_old_one_but_not_the_profile(new_token, server_url):
    async with await api_of(new_token, server_url, allergens=["egg"]) as api:
        safe = dish(max_price=300, without="soy", veg_type="veg")["id"]
        assert (await put(api, safe, 1, exclude_allergens=["soy"])).status_code == 200
        assert (await api.get("/api/cart")).json()["limits"]["allergens"] == ["egg", "soy"]
        after = (await api.delete("/api/cart/allergens")).json()
        assert after["limits"]["allergens"] == ["egg"] and len(after["items"]) == 1


NO_LIMIT = 1_000_000


async def test_turning_the_limit_back_on_takes_out_what_went_past_it(new_token, server_url):
    first = dish(max_price=300, veg_type="veg")
    other = dish(max_price=300, veg_type="nonveg")
    budget = 3 * first["price"] + other["price"]
    async with await api_of(new_token, server_url, default_budget=budget) as api:
        await put(api, first["id"], 3)
        await put(api, other["id"], 1)
        assert (await put(api, first["id"], 4)).json()["code"] == "LIMIT_EXCEEDED"
        await put(api, first["id"], 5, max_total=NO_LIMIT)
        # The first dish got the extra ones, so they come out there, not from the last dish.
        cart = (await api.delete("/api/cart/limit")).json()
        assert {i["dish_id"]: i["quantity"] for i in cart["items"]} == {
            first["id"]: 3,
            other["id"]: 1,
        }
        assert cart["total"] == budget and cart["limits"]["max_total"] is None
        assert (await put(api, first["id"], 4)).json()["code"] == "LIMIT_EXCEEDED"


async def test_a_dish_added_past_the_limit_goes(new_token, server_url):
    first = dish(max_price=300, veg_type="veg")
    other = dish(max_price=300, veg_type="nonveg")
    async with await api_of(new_token, server_url, default_budget=first["price"]) as api:
        await put(api, first["id"], 1)
        await put(api, other["id"], 2, max_total=NO_LIMIT)
        cart = (await api.delete("/api/cart/limit")).json()
        assert [(i["dish_id"], i["quantity"]) for i in cart["items"]] == [(first["id"], 1)]


async def test_what_fits_the_limit_stays(new_token, server_url):
    first = dish(max_price=300, veg_type="veg")
    async with await api_of(new_token, server_url, default_budget=2 * first["price"]) as api:
        await put(api, first["id"], 5, max_total=NO_LIMIT)
        cart = (await api.delete("/api/cart/limit")).json()
        assert [i["quantity"] for i in cart["items"]] == [2]


async def test_ending_a_lower_limit_takes_nothing_out(new_token, server_url):
    """A new chat drops "under 5000", which isn't the same as having had no limit."""
    first = dish(max_price=300, veg_type="veg")
    async with await api_of(new_token, server_url, default_budget=NO_LIMIT - 1) as api:
        await put(api, first["id"], 5, max_total=5000)
        cart = (await api.delete("/api/cart/limit")).json()
        assert [i["quantity"] for i in cart["items"]] == [5]
