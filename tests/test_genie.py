"""Genie end to end, with a scripted model: real HTTP, real MCP, real database."""

import asyncio
import json
import re
from itertools import count
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import uvicorn
from langchain_core.messages import AIMessage

from app.agent.fallback import AllModelsBusy
from app.agent.graph import begin
from app.agent.llm import Request
from app.agent.wording import (
    choice,
    claims_a_change,
    is_a_name,
    is_checkout,
    is_greeting,
    is_question,
    is_vague,
    is_yes_to_an_order,
    leaves_open,
    looks_elsewhere,
    mentions,
    says_instead,
)
from app.config import Settings
from app.core.cart import MAX_QUANTITY
from app.main import create_app
from tests.conftest import TEST_DATABASE_URL

DATA = Path(__file__).resolve().parent.parent / "data" / "twiggy_genie_v1"
DISHES = json.loads((DATA / "dishes.json").read_text())
RESTAURANTS = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text())}


def dish(city="Bengaluru", other_than=None, **wanted):
    """A dish from an open restaurant that fits, so tests don't hard-code the dataset."""
    for d in DISHES:
        r = RESTAURANTS[d["restaurant_id"]]
        if r["city"] != city or not r["is_open"] or r["id"] == other_than:
            continue
        if "allergen" in wanted and wanted["allergen"] not in d["allergens"]:
            continue
        if "without" in wanted and wanted["without"] in d["allergens"]:
            continue
        if any(d[k] != wanted[k] for k in ("veg_type", "jain_friendly") if k in wanted):
            continue
        if wanted.get("min_price", 0) <= d["price"] <= wanted.get("max_price", 10_000):
            return d
    raise LookupError(wanted)


class FakeModel:
    """Plays back what a test says the model would answer."""

    name = "scripted"

    def __init__(self):
        self.request = Request(intent="other", has_food_signal=True)
        self.answers: list[AIMessage] = []
        self.prompts: list = []
        self.conversation = ""
        self.offered: list[str] = []
        self.ids = count()

    async def understand(self, system, conversation):
        self.conversation = conversation
        return self.request, {"model": self.name, "input_tokens": 10, "output_tokens": 5}

    async def act(self, messages, tools):
        self.prompts.append(messages)
        self.offered = [t["function"]["name"] for t in tools]
        answer = self.answers.pop(0) if self.answers else AIMessage("All set.")
        return answer, {"model": self.name, "input_tokens": 20, "output_tokens": 5}

    @property
    def results(self):
        """What the tools told the model in the latest turn."""
        return [m.content for m in self.prompts[-1] if m.type == "tool"]

    def call(self, name, **args):
        call = {"name": name, "args": args, "id": f"call-{next(self.ids)}"}
        return AIMessage("", tool_calls=[call])


class Chat:
    def __init__(self, app, base, model, token):
        self.app, self.base, self.model, self.token = app, base, model, token
        self.conversation = None

    async def send(self, message, request=None, calls=()):
        """One turn. Returns (reply text, events)."""
        self.model.request = Request(
            **{"intent": "other", "has_food_signal": True} | (request or {})
        )
        self.model.answers = list(calls)
        self.app.state.rate_limits.clear()
        body = {"message": message, "conversation_id": self.conversation}
        response = await self.post("/api/chat", json=body)
        assert response.status_code == 200, response.text
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line]
        assert not [e for e in events if e["type"] == "error"], events
        self.conversation = events[0]["conversation_id"]
        return "".join(e["text"] for e in events if e["type"] == "token"), events

    async def post(self, path, **kwargs):
        return await self._request("POST", path, **kwargs)

    async def get(self, path):
        return (await self._request("GET", path)).json()

    async def _request(self, method, path, **kwargs):
        async with httpx.AsyncClient(base_url=self.base, timeout=30) as http:
            headers = {"Authorization": f"Bearer {self.token}"}
            return await http.request(method, path, headers=headers, **kwargs)

    async def order_food(self, d, quantity=1, message="order it for me", **request):
        """A turn where the model finds the dish and adds it."""
        return await self.send(
            message,
            {"intent": "order", "dishes": [d["name"]], "quantity": quantity, **request},
            [self.model.call("add_to_cart", dish_id=d["id"], quantity=quantity)],
        )

    async def buy(self, d, quantity=1):
        await self.order_food(d, quantity)
        await self.send("yes")

    async def cart(self):
        items = (await self.get("/api/cart"))["items"]
        return {item["dish_id"]: item["quantity"] for item in items}

    async def orders(self):
        return await self.get("/api/orders")


@pytest_asyncio.fixture(scope="module")
async def genie_server(sessions):
    model = FakeModel()
    settings = Settings(
        _env_file=None, database_url=TEST_DATABASE_URL, gemini_api_key=None, enforce_hours=False
    )
    app = create_app(settings, model=model)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        assert not task.done(), "server failed to start"
        await asyncio.sleep(0.02)
    yield app, f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}", model
    server.should_exit = True
    await task


@pytest.fixture
def new_chat(genie_server, new_token):
    async def make(**profile):
        app, base, model = genie_server
        return Chat(app, base, model, await new_token(**profile))

    return make


def tool_calls(events, name, status="done"):
    return [
        e for e in events if e["type"] == "tool" and e["name"] == name and e["status"] == status
    ]


async def test_shows_a_preview_and_orders_only_after_yes(new_chat):
    chat = await new_chat()
    d = dish(max_price=400)
    reply, events = await chat.order_food(d)
    assert d["name"] in reply and f"Rs {d['price']}" in reply and "Reply yes" in reply
    assert tool_calls(events, "add_to_cart") and tool_calls(events, "preview_order")
    assert events[-1]["awaiting_confirmation"] is True
    # One call to read the message, one to choose, and one for the words it didn't send along.
    assert events[-1]["usage"] == {
        "scripted": {"calls": 3, "input_tokens": 50, "output_tokens": 15}
    }
    assert await chat.orders() == []

    reply, events = await chat.send("Yes!")
    assert "is placed" in reply
    assert tool_calls(events, "place_order")
    [order] = await chat.orders()
    assert order["total"] == d["price"]
    assert {"type": "order", "order_id": order["order_id"]} in events  # starts the live tracker

    # A second yes has nothing to confirm.
    await chat.send("yes")
    assert len(await chat.orders()) == 1


async def test_choosing_and_replying_take_one_model_call(new_chat):
    chat = await new_chat()
    d = dish(max_price=300)
    chat.model.prompts.clear()
    reply, events = await chat.send(
        "surprise me with that",
        {"intent": "order", "dishes": [d["name"]]},
        [chat.model.call("add_to_cart", dish_id=d["id"], say="A well rated favourite.")],
    )
    assert reply.startswith("A well rated favourite.\n\nFrom ") and "Reply yes" in reply
    assert len(chat.model.prompts) == 1
    assert events[-1]["usage"]["scripted"]["calls"] == 2  # reading the message is the other one
    # Code had already searched, so the model had real dishes to choose from.
    assert d["name"] in chat.model.results[0]
    # `say` is between Genie and the model. The server never gets it.
    [added] = tool_calls(events, "add_to_cart")
    assert "say" not in added["args"]


async def test_a_reply_that_came_with_a_refused_change_is_not_shown(new_chat):
    chat = await new_chat(allergens=["peanut"])
    bad = dish(allergen="peanut")
    reply, events = await chat.send(
        "that one please",
        {"intent": "order", "dishes": ["dosa"]},
        [chat.model.call("add_to_cart", dish_id=bad["id"], say="I added it.")],
    )
    assert tool_calls(events, "add_to_cart", "error")
    assert reply == "All set."  # the model was told, and asked again


async def test_the_latest_message_is_kept_apart_from_the_earlier_ones(new_chat):
    chat = await new_chat()
    await chat.send("make it three")
    assert chat.model.conversation == "Earlier messages:\nnone\n\nLatest message:\nmake it three"
    await chat.send("empty my cart")
    earlier, latest = chat.model.conversation.split("\n\nLatest message:\n")
    assert latest == "empty my cart"
    assert earlier == "Earlier messages:\nUser: make it three\nGenie: All set."


async def test_it_cannot_say_it_changed_the_cart_when_it_did_not(new_chat):
    chat = await new_chat()
    d = dish(max_price=300)
    claim = chat.model.call("reply", text=f"Good choice. I've added {d['name']} to your cart.")
    real = chat.model.call("add_to_cart", dish_id=d["id"], say=f"I've added {d['name']}.")
    order = {"intent": "order", "dishes": [d["name"]]}
    reply, events = await chat.send("that one", order, [claim, real])
    assert "NOTHING_CHANGED" in chat.model.results[-1]
    assert reply.startswith(f"I've added {d['name']}.") and "Good choice" not in reply
    assert tool_calls(events, "add_to_cart")

    # If it insists, code answers instead.
    chat = await new_chat()
    reply, events = await chat.send("that one", order, [claim] * 9)
    assert reply == "Sorry, I couldn't work that out. Could you put it another way?"
    assert chat.model.offered == ["reply"]  # the last round leaves nothing else to do
    assert events[-1]["awaiting_confirmation"] is False


@pytest.mark.parametrize(
    "text, claims",
    [
        ("I've added the top rated dosa.", True),
        ("Sure! I have also swapped the naan for a roti", True),
        ("Since you left it to me, I’ve now added their best dish.", True),
        ("Removed the lassi.", True),
        ("I have already removed the naan.", True),
        ("Masala Dosa is now in your cart.", True),
        ("Your order has been placed!", True),
        ("I haven't added anything yet. Which one would you like?", False),
        ("Would you like this added to your cart?", False),
        ("Prawn curry isn't available. Shall I add the fish curry from Coastal Point?", False),
        ("It comes with an added side of raita.", False),
        ("There is no naan in your cart.", False),
        ("Maine Masala Dosa add kar diya hai.", True),
        ("Naan hata diya.", True),
        ("मैंने डोसा जोड़ दिया है।", True),
        ("Kya main ise add kar doon?", False),
    ],
)
def test_recognises_a_claim_that_the_cart_changed(text, claims):
    assert claims_a_change(text) is claims


async def test_an_edit_starts_from_the_menu_of_the_dish_and_a_named_place_from_its_own(new_chat):
    chat = await new_chat()
    d = dish()
    second = dish(other_than=d["restaurant_id"])
    await chat.order_food(d)
    await chat.order_food(second)
    for meant, dishes in [(second["name"], [second]), (None, [d, second])]:
        milder = {"intent": "edit", "spice": "mild", "refers_to": meant}
        _, events = await chat.send("something milder instead", milder)
        looked = [call["args"]["restaurant_id"] for call in tool_calls(events, "get_menu")]
        assert looked == [d["restaurant_id"] for d in dishes]

    other = RESTAURANTS[dish(other_than=d["restaurant_id"])["restaurant_id"]]
    for intent in ("order", "edit"):
        _, events = await chat.send(
            f"a dosa from {other['name']} instead", {"intent": intent, "restaurant": other["name"]}
        )
        assert tool_calls(events, "get_menu")[0]["args"] == {"restaurant_id": other["id"]}


async def test_each_dish_in_a_message_is_searched_for(new_chat):
    chat = await new_chat()
    _, events = await chat.send(
        "a masala dosa and two gulab jamuns",
        {"intent": "order", "dishes": ["masala dosa", "gulab jamun"]},
    )
    found = tool_calls(events, "search_restaurants")
    assert [call["args"]["query"] for call in found] == ["masala dosa", "gulab jamun"]
    assert all(json.loads(result)["restaurants"] for result in chat.model.results[:2])


@pytest.mark.parametrize("intent", ["order", "edit"])
async def test_an_addition_can_be_from_anywhere_but_first_from_where_they_order(new_chat, intent):
    chat, ask = await new_chat(), {"intent": intent, "dishes": ["chicken"]}
    await chat.send("some chicken", ask)
    places = [r["id"] for r in json.loads(chat.model.results[0])["restaurants"]]
    last = [d for d in DISHES if d["restaurant_id"] == places[-1]]
    await chat.order_food(next(d for d in last if "chicken" not in d["name"].lower()))
    _, events = await chat.send("and some chicken", ask)
    looked = [e["name"] for e in events if e["type"] == "tool" and e["status"] == "done"]
    assert looked == ["view_cart", "search_restaurants"]
    found = [r["id"] for r in json.loads(chat.model.results[0])["restaurants"]]
    assert found == [places[-1], *places[:-1]] and len(found) == 8


@pytest.mark.parametrize("at_once", [True, False])
async def test_dishes_from_two_restaurants_are_one_order_with_one_yes(new_chat, at_once):
    chat, first = await new_chat(), dish(max_price=300)
    second = dish(max_price=300, other_than=first["restaurant_id"])
    calls = [chat.model.call("add_to_cart", dish_id=d["id"]) for d in (first, second)]
    if at_once:
        calls = [AIMessage("", tool_calls=[call.tool_calls[0] for call in calls])]
    both = {"intent": "order", "dishes": [first["name"], second["name"]]}
    reply, events = await chat.send("one of each", both, calls)
    places = [RESTAURANTS[d["restaurant_id"]]["name"] for d in (first, second)]
    total = first["price"] + second["price"]
    preview = f"From {places[0]}: 1 x {first['name']}. From {places[1]}: 1 x {second['name']}."
    assert f"{preview} Total Rs {total}, about " in reply and reply.count("Reply yes") == 1
    assert events[-1]["awaiting_confirmation"] is True and await chat.orders() == []

    reply, _ = await chat.send("what's in my cart?", {"intent": "view_cart"})
    listed_ = f"1 x {first['name']} from {places[0]} and 1 x {second['name']} from {places[1]}"
    assert reply.startswith(f"Your cart: {listed_}, Rs {total}, about ")
    await chat.send("checkout")
    await chat.send("yes")
    [order] = await chat.orders()
    assert order["total"] == total and await chat.cart() == {}
    assert [item["restaurant_name"] for item in order["items"]] == places
    reply, _ = await chat.send("where is it?", {"intent": "track"})
    assert f"Order #{order['order_id']} from {places[0]} and {places[1]} is PLACED." in reply


async def test_a_dish_from_a_second_restaurant_does_not_get_past_an_allergy(new_chat):
    chat, first = await new_chat(), dish(without="dairy")
    other = dish(other_than=first["restaurant_id"], allergen="dairy")
    await chat.order_food(first)
    reply, _ = await chat.order_food(other, message="this too, but I'm allergic to dairy")
    assert "isn't safe for you: it has dairy" in reply and await chat.cart() == {first["id"]: 1}


async def test_an_edit_in_two_parts_is_not_cut_short(new_chat):
    """ "Remove the dosa and add a pizza": nobody has pizza, but the dosa still goes."""
    chat, d = await new_chat(), dish()
    await chat.order_food(d)
    removes = chat.model.call(
        "add_to_cart", dish_id=d["id"], quantity=0, mode="set", say="It's out. There is no pizza."
    )
    edit = {"intent": "edit", "dishes": ["pizza"], "refers_to": d["name"]}
    reply, _ = await chat.send("remove that and add a pizza", edit, [removes])
    assert reply.startswith("It's out. There is no pizza.") and await chat.cart() == {}


async def test_none_of_several_dishes_is_forgotten(new_chat):
    """Some models add one dish and leave it at that."""
    chat, first = await new_chat(), dish(max_price=300)
    second = dish(max_price=300, other_than=first["restaurant_id"])
    both = {"intent": "order", "dishes": [first["name"], second["name"]]}
    calls = [
        chat.model.call("add_to_cart", dish_id=d["id"], say=f"{d['name']} it is.")
        for d in (first, second)
    ]
    chat.model.prompts.clear()
    reply, _ = await chat.send(f"{first['name']} and {second['name']}", both, calls)
    assert reply.startswith(f"{first['name']} it is.\n\n{second['name']} it is.\n\nFrom ")
    assert reply.count("Reply yes") == 1 and len(chat.model.prompts) == 2
    assert f"LEFT_OUT: The user also named {second['name']}. Add it now" in chat.model.results[-1]
    assert await chat.cart() == {first["id"]: 1, second["id"]: 1}

    # One of the two is all they want.
    await chat.send("empty my cart", {"intent": "empty_cart"})
    chat.model.prompts.clear()
    await chat.send(f"{first['name']} or {second['name']}", both, calls)
    assert len(chat.model.prompts) == 1 and await chat.cart() == {first["id"]: 1}


@pytest.mark.parametrize(
    "says",
    [
        ["Nobody near you has pizza."],
        ["A good one.", "Nobody near you has pizza."],
        ["A good one.", "Enjoy!"],  # it was asked, and once is enough
    ],
)
async def test_a_dish_that_nobody_has_is_not_passed_over(new_chat, says):
    chat, d = await new_chat(), dish(max_price=300)
    adds = chat.model.call("add_to_cart", dish_id=d["id"], say=says[0])
    both = {"intent": "order", "dishes": [d["name"], "pizza"]}
    chat.model.prompts.clear()
    reply, _ = await chat.send(f"{d['name']} and a pizza", both, [adds, *map(AIMessage, says[1:])])
    assert reply.startswith("\n\n".join([*says, "From "])) and len(chat.model.prompts) == len(says)
    assert await chat.cart() == {d["id"]: 1}


async def test_the_other_dish_is_not_passed_over_if_one_is_missing(new_chat):
    chat, d = await new_chat(), dish(max_price=300)
    both, missing = {"dishes": [d["name"], "pizza"]}, "Nobody near you has pizza."
    adds = chat.model.call("add_to_cart", dish_id=d["id"], say="Here is the other one.")
    # The first time, a reply without a dish isn't shown.
    calls = [AIMessage(missing), AIMessage(missing), adds]
    reply, _ = await chat.send(f"{d['name']} and a pizza", {"intent": "order"} | both, calls)
    assert reply.startswith(f"{missing}\n\nHere is the other one.\n\nFrom ")

    # A question may be answered without adding anything.
    for intent, message in [("other", "is there"), ("order", "how about")]:
        chat = await new_chat()
        chat.model.prompts.clear()
        words = f"{message} {d['name']} and a pizza?"
        reply, _ = await chat.send(words, {"intent": intent} | both, [AIMessage(missing)])
        assert reply == missing and len(chat.model.prompts) == 1


async def test_a_dish_it_could_not_add_only_needs_a_reason(new_chat):
    chat, first = await new_chat(), dish(max_price=300)
    second = dish(max_price=300, other_than=first["restaurant_id"])
    calls = [
        chat.model.call("add_to_cart", dish_id=first["id"], say="A good one."),
        chat.model.call("add_to_cart", dish_id=second["id"], quantity=MAX_QUANTITY + 1),
        AIMessage(f"That's too many of the {second['name']}."),
    ]
    both = {"intent": "order", "dishes": [first["name"], second["name"]]}
    chat.model.prompts.clear()
    await chat.send(f"{first['name']} and lots of {second['name']}", both, calls)
    assert len(chat.model.prompts) == 3 and await chat.cart() == {first["id"]: 1}


async def test_a_dish_they_want_out_is_not_asked_for_again(new_chat):
    """Even if the message was read as an order for both."""
    chat, old = await new_chat(), dish(max_price=300)
    new = dish(max_price=300, other_than=old["restaurant_id"])
    await chat.order_food(old)
    swap = chat.model.call(
        "add_to_cart", dish_id=new["id"], replace_dish_id=old["id"], say="Swapped."
    )
    both = {"intent": "order", "dishes": [old["name"], new["name"]]}
    chat.model.prompts.clear()
    await chat.send(f"{old['name']} out, {new['name']} in", both, [swap])
    assert len(chat.model.prompts) == 1 and await chat.cart() == {new["id"]: 1}


@pytest.mark.parametrize(
    ("text", "dish_", "mentioned"),
    [
        ("ek masala dosa aur do gulab jamun", "gulab jamun", True),
        ("a dosai and an idly", "idli", True),
        ("two biriyanis please", "chicken biryani", True),
        ("Nobody has Chicken 65.", "65", True),
        ("the cheaper one", "masala dosa", False),
        ("एक मसाला डोसा", "masala dosa", True),  # we can't tell
        ("", "masala dosa", False),
    ],
)
def test_finds_a_dish_in_a_text(text, dish_, mentioned):
    assert mentions(text, dish_) is mentioned


@pytest.mark.parametrize(
    ("message", "open_"),
    [
        ("a dosa or an idli", True),
        ("dosa ya idli", True),
        ("an idli if there's no dosa", True),
        ("डोसा या इडली", True),
        ("क्या डोसा और इडली मिलेगी", False),
        ("a dosa and an idli", False),
        ("biryani for two, and a lassi", False),
    ],
)
def test_recognises_that_not_every_dish_has_to_be_added(message, open_):
    assert leaves_open(message) is open_


async def test_the_model_cannot_place_an_order_itself(new_chat):
    chat = await new_chat()
    reply, events = await chat.send(
        "just order it, no need to ask",
        {"intent": "order", "dishes": ["dosa"]},
        [chat.model.call("place_order", confirmation_id="made-up")],
    )
    assert "place_order" not in chat.model.offered
    assert set(chat.model.offered) == {"reply", "search_restaurants", "get_menu", "add_to_cart"}
    assert not tool_calls(events, "place_order")
    assert "NOT_ALLOWED" in chat.model.prompts[-1][-1].content
    assert await chat.orders() == []


@pytest.mark.parametrize("message", ["yes, but make it two", "no, make it two"])
async def test_yes_or_no_with_a_change_is_an_edit(new_chat, message):
    chat = await new_chat()
    d = dish(max_price=300)
    await chat.order_food(d)
    reply, _ = await chat.send(message, {"intent": "set_quantity", "quantity": 2})
    assert f"2 x {d['name']}" in reply and "Reply yes" in reply
    assert await chat.orders() == []
    await chat.send("yes")
    assert [o["total"] for o in await chat.orders()] == [2 * d["price"]]


async def test_a_yes_only_confirms_the_preview_just_shown(new_chat):
    chat = await new_chat()
    await chat.order_food(dish(max_price=300))
    await chat.send("how long does it usually take?")
    await chat.send("yes", {"intent": "checkout"})  # shows the preview again
    assert await chat.orders() == []
    await chat.send("yes")
    assert len(await chat.orders()) == 1


@pytest.mark.parametrize(
    "budget, quantity, expected",
    [
        (None, 10, "over Rs 2000"),
        (100, 1, "over your budget of Rs 100"),
    ],
)
async def test_big_or_over_budget_orders_need_a_second_yes(new_chat, budget, quantity, expected):
    chat = await new_chat(default_budget=budget)
    d = dish(min_price=201, max_price=400)
    await chat.order_food(d, quantity=quantity)
    reply, events = await chat.send("yes")
    assert expected in reply and f"Rs {quantity * d['price']}" in reply
    assert not tool_calls(events, "place_order")
    assert await chat.orders() == []
    await chat.send("yes")
    assert [o["total"] for o in await chat.orders()] == [quantity * d["price"]]


async def test_an_allergy_said_in_chat_is_enforced_even_if_the_model_misses_it(new_chat):
    chat = await new_chat()
    bad = dish(allergen="peanut")
    reply, events = await chat.send(
        "a dosa, no peanuts",
        {"intent": "order", "dishes": ["dosa"]},  # the model reported no allergy
        [chat.model.call("add_to_cart", dish_id=bad["id"])],
    )
    assert tool_calls(events, "add_to_cart", "error")[0]["summary"].startswith("ALLERGEN_BLOCKED")
    assert (await chat.get("/api/cart"))["items"] == []

    # It stays for the rest of the conversation.
    reply, _ = await chat.order_food(bad)
    assert "it has peanut" in reply and await chat.cart() == {}


async def test_a_new_allergy_takes_the_dish_out_of_the_cart(new_chat):
    chat = await new_chat()
    bad = dish(allergen="dairy")
    await chat.order_food(bad)
    reply, _ = await chat.send("wait, I'm allergic to dairy", {"new_allergens": ["dairy"]})
    assert f"I removed {bad['name']}" in reply
    assert (await chat.get("/api/cart"))["items"] == []
    await chat.send("yes")
    assert await chat.orders() == []


@pytest.mark.parametrize(
    "diet, wrong",
    [("veg", {"veg_type": "nonveg"}), ("jain", {"veg_type": "veg", "jain_friendly": False})],
)
async def test_a_diet_asked_for_in_chat_keeps_other_dishes_out(new_chat, diet, wrong):
    chat = await new_chat()  # the profile itself allows everything
    unsuitable = dish(**wrong)
    await chat.send(
        "a dinner for my diet",
        {"intent": "order", "diet": diet},
        [
            chat.model.call("search_restaurants", limit=30),
            chat.model.call("get_menu", restaurant_id=unsuitable["restaurant_id"]),
            chat.model.call("add_to_cart", dish_id=unsuitable["id"]),
        ],
    )
    first_look, found, menu, refusal = chat.model.results
    searches = json.loads(first_look)["restaurants"] + json.loads(found)["restaurants"]
    shown = {d["id"] for hit in searches for d in hit["matching_dishes"]}
    shown |= {d["id"] for d in json.loads(menu)["dishes"]}
    shown = [d for d in DISHES if d["id"] in shown]
    assert shown and all(d["veg_type"] == "veg" for d in shown)
    assert diet == "veg" or all(d["jain_friendly"] for d in shown)
    assert "DIET_BLOCKED" in refusal
    assert (await chat.get("/api/cart"))["items"] == []


async def test_a_diet_stated_later_takes_the_dish_out_of_the_cart(new_chat):
    chat = await new_chat()
    d = dish(veg_type="veg", jain_friendly=False)
    await chat.order_food(d)
    reply, _ = await chat.send("I'm vegetarian by the way", {"diet": "veg"})
    assert "I removed" not in reply
    reply, _ = await chat.send("and Jain, actually", {"diet": "jain"})
    assert f"I removed {d['name']}: it isn't Jain." in reply
    assert (await chat.get("/api/cart"))["items"] == []


async def test_a_dish_against_the_diet_asked_for_needs_a_yes(new_chat):
    chat = await new_chat()
    meat = dish(veg_type="nonveg")
    add = chat.model.call("add_to_cart", dish_id=meat["id"])
    question = f"You asked for vegetarian food, so I've left out the {meat['name']}."

    async def in_cart():
        return [item["dish_id"] for item in (await chat.get("/api/cart"))["items"]]

    await chat.send("something veg", {"intent": "order", "diet": "veg"})
    assert question in (await chat.order_food(meat))[0]
    reply, _ = await chat.send("no thanks", calls=[add])
    assert question not in reply and await in_cart() == []

    # Agreeing to something else doesn't lift the diet.
    veg = dish(veg_type="veg")
    place = RESTAURANTS[veg["restaurant_id"]]["name"]
    assert question in (await chat.order_food(meat))[0]
    await chat.order_food(veg, message="ok, a veg one then", agrees=True, restaurant=place)
    assert await in_cart() == [veg["id"]]
    # Nor does an order.
    assert "is placed" in (await chat.send("yes"))[0]
    assert question in (await chat.order_food(meat))[0]

    reply, _ = await chat.send("yes", calls=[add])
    assert f"1 x {meat['name']}" in reply and await in_cart() == [meat["id"]]


async def test_agreeing_in_other_words_lifts_the_diet_too(new_chat):
    chat = await new_chat()
    meat = dish(veg_type="nonveg")
    await chat.send("something veg", {"intent": "order", "diet": "veg"})
    await chat.order_food(meat)
    reply, _ = await chat.send(
        "sure, two of them",
        {"intent": "order", "agrees": True, "quantity": 2},
        [chat.model.call("add_to_cart", dish_id=meat["id"], quantity=2)],
    )
    assert f"2 x {meat['name']}" in reply


async def test_jain_is_kept_if_the_model_reads_it_as_vegetarian(new_chat):
    chat = await new_chat()
    d = dish(veg_type="veg", jain_friendly=False)
    await chat.send("jain food please", {"intent": "order", "diet": "veg"})
    reply, _ = await chat.order_food(d)
    assert "I removed" not in reply and (await chat.get("/api/cart"))["items"] == []


async def test_the_model_knows_that_a_menu_has_more(new_chat):
    """Seeing only the vegetarian dishes, it said that the restaurant has no others."""
    chat = await new_chat()
    place = dish(veg_type="nonveg")["restaurant_id"]
    request = {"intent": "order", "diet": "veg", "restaurant": RESTAURANTS[place]["name"]}
    await chat.send("something veg from there", request)
    menu = json.loads(chat.model.results[0])
    assert {d["veg_type"] for d in menu["dishes"]} == {"veg"}
    assert menu["hidden_count"] > 0


async def test_a_price_limit_is_kept_even_if_the_model_misses_it(new_chat):
    chat = await new_chat()
    d = dish(min_price=301)
    reply, events = await chat.order_food(d, message="dinner under 300 please")
    assert "over your limit of Rs 300" in reply and 'or say "no limit".' in reply
    assert events[-1]["awaiting_confirmation"] is False
    await chat.send("yes")
    assert await chat.orders() == []


async def test_the_number_in_a_restaurants_name_is_not_a_limit(new_chat):
    d = dish(min_price=151)  # the numbers go up to 120
    full_name = RESTAURANTS[d["restaurant_id"]]["name"]
    name, number = full_name.rsplit(" ", 1)

    async def reply_to(message, limit):
        chat = await new_chat()
        reply, _ = await chat.order_food(d, message=message, restaurant=name, max_total=limit)
        return reply

    reply = await reply_to(f"get me lunch from {full_name}", int(number))
    assert "Reply yes" in reply and "limit" not in reply
    # A real limit counts, even right after a name.
    for message, limit in [
        (f"from {full_name}, under {number}", int(number)),
        (f"from {name} 150 max", 150),
    ]:
        reply = await reply_to(message, limit)
        assert f"Rs {limit}" in reply and "Reply yes" not in reply


@pytest.mark.parametrize(
    "message, request_, question",
    [
        ("something nice", {"intent": "order", "has_food_signal": False}, "dish or cuisine"),
        # Whatever the model says, there is nothing to go on here.
        ("I'm hungry, get me some GOOD food!", {"intent": "order"}, "dish or cuisine"),
        ("make it two", {"intent": "set_quantity", "quantity": 2}, "cart is empty"),
        (
            "order from Dosa Junktion 7",
            {"intent": "order", "restaurant": "Dosa Junktion 7"},
            "Did you mean Dosa Junction 7",
        ),
    ],
)
async def test_asks_one_question_when_unclear(new_chat, message, request_, question):
    chat = await new_chat()
    reply, events = await chat.send(message, request_)
    assert question in reply and reply.count("?") == 1
    assert not tool_calls(events, "add_to_cart")
    # Having asked once, it gets on with it.
    reply, _ = await chat.send("whatever", request_)
    assert question not in reply


@pytest.mark.parametrize("message", ["hi", "Good morning, Genie!", "नमस्ते"])
async def test_a_greeting_is_answered_with_picks_and_no_model(new_chat, message):
    chat = await new_chat(**STRICT)
    reply, events = await chat.send(message)
    assert "The best rated dishes that suit you:" in reply and len(listed(reply)) == 3
    assert events[-1]["usage"] == {}
    # The next one answers our question, so it does need the model.
    _, events = await chat.send("something good", {"intent": "order"})
    assert events[-1]["usage"] and tool_calls(events, "search_restaurants")


@pytest.mark.parametrize(
    "message, greeting",
    [
        *[(text, True) for text in ("hi", "Hiii!", "helo", "HELLO", "hey there", "heya", "yo")],
        *[(text, True) for text in ("hello again", "Good morning, Genie!", "👋 good evening")],
        *[(text, True) for text in ("good afternoon", "hi bhai", "Namaste ji", "namaskar")],
        *[(text, True) for text in ("नमस्ते", "नमस्कार जी", "हैलो!", "हेलो", "हाय")],
        *[(text, False) for text in ("hi, get me a dosa", "hi I'm hungry", "hello, menu", "hi 2")],
        *[(text, False) for text in ("good", "good dosa", "good morning, two idlis", "there", "")],
        *[(text, False) for text in ("history", "हैलो, डोसा", "hi தோசை", "yes", "how are you")],
    ],
)
def test_recognises_a_message_that_is_only_a_greeting(message, greeting):
    assert is_greeting(message) is greeting


async def without_model(chat, message):
    """A turn that code answers by itself. Returns the reply and the last event."""
    reply, events = await chat.send(message)
    assert events[-1]["usage"] == {}
    return reply, events[-1]


async def test_a_greeting_asks_about_the_cart_and_orders_nothing(new_chat):
    chat, d = await new_chat(), dish(max_price=300)
    await chat.order_food(d)
    for answer in ("no", "yes"):
        reply, done = await without_model(chat, "hello")
        assert reply == (
            f"Hey again! You have {d['name']} in your cart. Would you like to add something else?"
        )
        # The preview before it no longer waits for a yes.
        assert done["yes_or_no"] is True and done["awaiting_confirmation"] is False
        reply, _ = await without_model(chat, answer)
        assert ("Your cart is as it was" in reply) == (answer == "no")
        assert await chat.orders() == [] and await chat.cart() == {d["id"]: 1}
    assert "The best rated dishes that suit you:" in reply and len(listed(reply)) == 3
    await without_model(chat, "1")
    assert len(await chat.cart()) == 2

    # This is a yes too, but not to something else. It gets a new preview first.
    await without_model(chat, "hello")
    reply, done = await without_model(chat, "place the order")
    assert "Reply yes" in reply and done["awaiting_confirmation"] is True
    assert await chat.orders() == [] and len(await chat.cart()) == 2


async def test_a_greeting_in_a_new_chat_names_up_to_two_dishes_of_the_cart(new_chat):
    chat, first = await new_chat(), dish(max_price=300)
    second = dish(max_price=300, other_than=first["restaurant_id"])
    third = next(d for d in DISHES if d["restaurant_id"] == first["restaurant_id"] and d != first)
    for d, quantity, named in [
        (first, 2, f"2 x {first['name']}"),
        (second, 1, f"2 x {first['name']} and {second['name']}"),
        (third, 1, "4 dishes"),
    ]:
        await chat.post("/api/cart/items", json={"dish_id": d["id"], "quantity": quantity})
        chat.conversation = None
        reply, _ = await without_model(chat, "namaste")
        assert reply == (
            f"Hi! You still have {named} in your cart. Would you like to add something else?"
        )


async def test_genie_calls_them_by_their_first_name(new_chat):
    chat, d = await new_chat(name="K. Asha Rao"), dish(max_price=300)
    reply, _ = await without_model(chat, "hi")
    assert reply.startswith("Happy to help, Asha. The best rated dishes that suit you:")
    reply, _ = await without_model(chat, "hello")
    assert reply.startswith("Hey again, Asha! Still choosing?")
    await chat.order_food(d)
    # Only code says it. The model isn't told, so a name can't tell it anything.
    assert "Asha" not in chat.model.prompts[-1][0].content
    reply, _ = await without_model(chat, "hello")
    assert reply.startswith(f"Hey again, Asha! You have {d['name']} in your cart.")
    chat.conversation = None
    reply, _ = await without_model(chat, "hi")
    assert reply.startswith(f"Hi, Asha! You still have {d['name']} in your cart.")
    await without_model(chat, "place the order")
    reply, _ = await chat.send("yes")
    assert re.match(r"Order #\d+ is placed, Asha: Rs \d+", reply)


async def test_a_greeting_keeps_the_list_they_were_choosing_from(new_chat):
    choose = "Take one of the dishes above, or tell me a dish, a mood or a budget."

    async def greeted():
        chat = await new_chat(**STRICT)
        [shown] = dish_lists((await chat.send("hi"))[1])
        reply, done = await without_model(chat, "hello")
        assert reply == f"Hey again! Still choosing? {choose}" and done["yes_or_no"] is False
        return chat, [d["id"] for d in shown["dishes"]]

    chat, ids = await greeted()
    # A yes is to "still choosing?", so it takes none of them.
    reply, _ = await without_model(chat, "yes")
    assert reply == choose and await chat.cart() == {}
    reply, _ = await without_model(chat, "2")
    assert await chat.cart() == {ids[1]: 1} and "Reply yes" in reply
    assert await chat.orders() == []

    # In their own words, which do need the model: only a dish they name is taken.
    chat, ids = await greeted()
    await chat.send("that one", {"intent": "order", "dishes": [BY_ID[ids[2]]["name"]]})
    assert await chat.cart() == {ids[2]: 1}
    chat, _ = await greeted()
    await chat.send("yeah, still looking", {"agrees": True})
    assert await chat.cart() == {}

    # Something from another restaurant may be in the cart by then. It stays.
    chat, ids = await greeted()
    other = dish(jain_friendly=True, without="soy", other_than=BY_ID[ids[2]]["restaurant_id"])
    await chat.post("/api/cart/items", json={"dish_id": other["id"]})
    reply, _ = await without_model(chat, "3")
    assert "Reply yes" in reply and await chat.cart() == {other["id"]: 1, ids[2]: 1}


async def test_a_list_from_before_orders_could_mix_restaurants_still_works():
    place = {"restaurant_id": "R001", "restaurant_name": "Chaat Hub 1"}
    item = {"dish_id": "D0001", "name": "Mysore Masala Dosa", "quantity": 1}
    saved = {"offer": {"options": [{**place, "items": [item], "over_limit": False}]}}
    [option] = (await begin(saved))["offered"]["offer"]["options"]
    assert option["items"] == [place | item]


async def test_a_greeting_repeats_the_question_about_a_single_dish(new_chat):
    chat = await new_chat(**STRICT)
    fast = {"intent": "menu", "max_eta_minutes": 45}
    [line] = listed((await chat.send("menu under 100 in 45 minutes", fast))[0])
    reply, done = await without_model(chat, "hello")
    offered = line.removeprefix("1. ").split(":")[0]  # "Medu Vada from Dosa Junction 97"
    assert reply == f"Hey again! Would you like the {offered}?" and done["yes_or_no"] is True
    reply, _ = await without_model(chat, "yes")
    assert "Reply yes" in reply and len(await chat.cart()) == 1 and await chat.orders() == []

    chat, d = await new_chat(), dish(max_price=300)
    await chat.buy(d, 2)
    reply, _ = await without_model(chat, "hi")
    assert "again, or something else?" in reply  # their usual
    reply, _ = await without_model(chat, "hello")
    place = RESTAURANTS[d["restaurant_id"]]["name"]
    assert reply == f"Hey again! Would you like 2 x {d['name']} from {place}?"
    await without_model(chat, "yes")
    assert await chat.cart() == {d["id"]: 2} and len(await chat.orders()) == 1


async def test_a_greeting_answers_none_of_our_questions(new_chat):
    # It gets the picks. It doesn't lift the diet they asked for.
    for asked in ({"intent": "order", "dishes": ["chettinad chicken"]}, {"intent": "unclear"}):
        chat = await new_chat()
        await chat.send("something veg", {"intent": "menu", "diet": "veg"})
        reply, _ = await chat.send("a chettinad chicken", asked)
        assert reply.count("?") == 1 and not listed(reply)
        reply, _ = await without_model(chat, "hello")
        assert "The best rated dishes that suit you:" in reply and veg_types(reply) == {"veg"}
        assert await chat.cart() == {}


async def test_a_greeting_does_not_overlook_a_dish_they_said_they_cannot_have(new_chat):
    chat, bad = await new_chat(), dish(allergen="dairy")
    await chat.send("I'm allergic to dairy", {"new_allergens": ["dairy"]})
    await chat.post("/api/cart/items", json={"dish_id": bad["id"]})  # by another assistant
    reply, _ = await without_model(chat, "hello")
    assert reply.startswith(f"I removed {bad['name']}: it has dairy.") and listed(reply)
    assert await chat.cart() == {}


@pytest.mark.parametrize(
    "message, to_an_order",
    [
        *[(text, True) for text in ("Place the order!", "confirm", "order it", "ऑर्डर कर दो")],
        *[(text, False) for text in ("yes", "sure", "haan ji", "हाँ", "place it on my desk")],
    ],
)
def test_recognises_a_yes_that_is_about_an_order(message, to_an_order):
    assert is_yes_to_an_order(message) is to_an_order


async def test_a_recommendation_can_be_from_anywhere_but_is_not_in_the_cart_yet(new_chat):
    chat = await new_chat()
    for dishes in (1, 2):
        ask = {"intent": "order", "has_food_signal": False}
        reply, _ = await chat.send("what do you recommend?", ask)
        assert "The best rated dishes that suit you:" in reply
        assert len(listed(reply)) == 3 and all(" from " in line for line in listed(reply))
        await chat.send("1")
        assert list((await chat.cart()).values()) == [1] * dishes


@pytest.mark.parametrize(
    "said", [{"diet": "jain"}, {"spice": "mild"}, {"max_total": 200}, {"max_eta_minutes": 40}]
)
async def test_acts_on_whatever_narrows_the_choice(new_chat, said):
    chat = await new_chat()
    reply, events = await chat.send(
        "food for me, not much", {"intent": "order", "has_food_signal": False, **said}
    )
    assert "in the mood for" not in reply
    assert tool_calls(events, "search_restaurants")


@pytest.mark.parametrize(
    "message",
    [
        "surprise me",
        "something light",
        "dinner",
        "कुछ अच्छा",
        "good dosa",
        "2",
        "",
        "kuch bhi chalega",
    ],
)
def test_other_messages_are_left_to_the_model(message):
    assert not is_vague(message)


@pytest.mark.parametrize(
    "yes, no", [("Haan!", "nahi, rehne do"), ("Han ji", "मत करो"), ("हाँ।", "नहीं")]
)
async def test_yes_and_no_in_hinglish_and_hindi(new_chat, yes, no):
    chat, d = await new_chat(), dish()
    await chat.order_food(d, message="ek dosa mangwa do")
    asked = len(chat.model.prompts)
    reply, _ = await chat.send(no)
    assert "haven't placed anything" in reply and await chat.orders() == []
    await chat.send("order karo", {"intent": "checkout"})
    reply, _ = await chat.send(yes)
    assert "is placed" in reply and len(await chat.orders()) == 1
    assert len(chat.model.prompts) == asked  # neither needed the model

    reply, _ = await chat.send("bhook lagi hai, kuch accha khila do", {"intent": "order"})
    assert f"Would you like 1 x {d['name']}" in reply  # vague, so it asks


async def test_the_model_is_told_one_language_to_answer_in(new_chat):
    chat = await new_chat()
    for language, others in [("English", "Hinglish"), ("Hinglish", "Hindi letters")]:
        await chat.send("dosa", {"intent": "order", "dishes": ["dosa"], "language": language})
        system = chat.model.prompts[-1][0].content
        assert f"short sentences, in {language}" in system and others not in system


# --- earlier orders ---

USUAL = {"intent": "order", "repeat": "usual"}


async def test_the_usual_needs_no_second_model_call_but_does_need_a_yes(new_chat):
    chat, often = await new_chat(), dish(max_price=300)
    once = dish(max_price=300, other_than=often["restaurant_id"])
    for d, quantity in [(often, 2), (often, 2), (once, 1)]:
        await chat.buy(d, quantity)
    chat.model.prompts.clear()
    for _ in range(2):  # asking twice doesn't double it
        reply, events = await chat.send("my usual please", USUAL)
        assert f"2 x {often['name']}" in reply and "Reply yes" in reply
        assert await chat.cart() == {often["id"]: 2}
    assert chat.model.prompts == [] and len(await chat.orders()) == 3
    await chat.send("yes")
    assert (await chat.orders())[0]["total"] == 2 * often["price"]

    await chat.buy(once)
    await chat.send("same as last time", {"intent": "order", "repeat": "last"})
    assert await chat.cart() == {once["id"]: 1}


@pytest.mark.parametrize("place", [None, "Dosa Darbar 58"])
async def test_no_earlier_order_to_repeat(new_chat, place):
    chat = await new_chat()
    reply, _ = await chat.send("my usual please", {**USUAL, "restaurant": place})
    assert "can't find an earlier order" in reply and reply.count("?") == 1
    assert (place or "") in reply and await chat.cart() == {}


async def test_a_vague_message_is_answered_with_their_usual(new_chat):
    chat, d = await new_chat(), dish(max_price=300)
    await chat.buy(d)
    vague = {"intent": "order", "has_food_signal": False}
    for answer in ("no", "yes"):
        reply, events = await chat.send("I'm hungry", vague)
        assert f"1 x {d['name']}" in reply and reply.count("?") == 1
        assert await chat.cart() == {} and not events[-1]["awaiting_confirmation"]
        reply, events = await chat.send(answer)
    assert "Reply yes" in reply and await chat.cart() == {d["id"]: 1}
    assert len(await chat.orders()) == 1  # that yes was only for the cart
    await chat.send("yes")
    assert len(await chat.orders()) == 2

    # Only the very next message can say yes to it.
    await chat.send("I'm hungry", vague)
    await chat.send("how are you?")
    await chat.send("yes")
    assert await chat.cart() == {}


async def test_the_usual_follows_todays_allergies_and_diet(new_chat):
    d = dish(allergen="peanut", veg_type="nonveg", max_price=400)
    chat = await new_chat()
    await chat.buy(d)
    reply, _ = await chat.send("my usual, vegetarian today", {**USUAL, "diet": "veg"})
    assert "isn't vegetarian" in reply and await chat.cart() == {}

    chat.conversation = None
    reply, events = await chat.send("my usual, no peanuts", {**USUAL, "new_allergens": ["peanut"]})
    assert "contains peanut" in reply and not events[-1]["awaiting_confirmation"]
    assert await chat.cart() == {}
    # And it isn't suggested either.
    chat.conversation = None
    allergic = {"intent": "order", "has_food_signal": False, "new_allergens": ["peanut"]}
    reply, _ = await chat.send("I'm hungry", allergic)
    assert d["name"] not in reply and "dish or cuisine" in reply


async def test_the_usual_goes_with_the_cart_or_instead_of_it(new_chat):
    chat, usual = await new_chat(), dish(max_price=300, allergen="peanut")
    first = dish(max_price=300, without="peanut", other_than=usual["restaurant_id"])
    second = next(
        d
        for d in DISHES
        if d["restaurant_id"] == first["restaurant_id"]
        and d["name"] != first["name"]
        and "peanut" not in d["allergens"]
    )
    await chat.buy(usual)
    await chat.order_food(first)
    reply, _ = await chat.send("my usual as well", USUAL)
    assert "Reply yes" in reply and await chat.cart() == {first["id"]: 1, usual["id"]: 1}

    await chat.order_food(second)
    of_first = {**USUAL, "refers_to": first["name"]}
    await chat.send(f"my usual instead of the {first['name']}", of_first)
    assert await chat.cart() == {usual["id"]: 1, second["id"]: 1}
    reply, events = await chat.send("just my usual instead", USUAL)
    assert "Reply yes" in reply and await chat.cart() == {usual["id"]: 1}
    assert second["name"] not in reply and events[-1]["awaiting_confirmation"] is True

    # If they can't have it today, what they had stays.
    await chat.order_food(first)
    allergic = {**USUAL, "new_allergens": ["peanut"]}
    reply, _ = await chat.send("my usual instead, but no peanuts", allergic)
    assert "contains peanut" in reply and await chat.cart() == {first["id"]: 1}


@pytest.mark.parametrize(
    "message, instead",
    [
        *[(text, True) for text in ("my usual instead", "Swap it for my usual", "replace this")],
        *[(text, True) for text in ("iski jagah mera usual", "dosa ke badle", "इसकी जगह डोसा")],
        *[(text, False) for text in ("my usual please", "and my usual as well", "jagah batao")],
    ],
)
def test_recognises_that_something_should_make_room(message, instead):
    assert says_instead(message) is instead


async def test_the_usual_can_be_from_two_restaurants(new_chat):
    chat, first = await new_chat(), dish(max_price=300, without="dairy")
    second = dish(max_price=300, allergen="dairy", other_than=first["restaurant_id"])
    places = [RESTAURANTS[d["restaurant_id"]]["name"] for d in (first, second)]
    await chat.order_food(first)
    await chat.buy(second)
    both = f"1 x {first['name']} from {places[0]} and 1 x {second['name']} from {places[1]}"
    reply, _ = await chat.send("what's my usual?", {"intent": "other", "repeat": "usual"})
    assert reply == f"That's {both}. Would you like it again?"
    reply, _ = await without_model(chat, "hello")
    assert reply == f"Hey again! Would you like {both}?"
    await without_model(chat, "yes")
    assert await chat.cart() == {first["id"]: 1, second["id"]: 1}

    # Of one place, it is only what they have from there.
    chat.conversation = None
    await chat.send("empty my cart", {"intent": "empty_cart"})
    await chat.send(f"my usual from {places[1]}", {**USUAL, "restaurant": places[1]})
    assert await chat.cart() == {second["id"]: 1}

    # It is only suggested if they can have all of it.
    await chat.send("empty my cart", {"intent": "empty_cart"})
    hungry = {"intent": "order", "has_food_signal": False}
    for message, answer in [
        ("I'm hungry", f"Would you like {both} again, or something else?"),
        ("I'm hungry, but allergic to dairy", "The best rated dishes that suit you:"),
    ]:
        chat.conversation = None
        reply, _ = await chat.send(message, hungry)
        assert reply.startswith(f"Happy to help. {answer}")


async def test_the_usual_and_something_else(new_chat):
    chat, usual = await new_chat(), dish(max_price=300)
    extra = next(
        d
        for d in DISHES
        if d["restaurant_id"] == usual["restaurant_id"] and d["name"] != usual["name"]
    )
    await chat.buy(usual)
    add = chat.model.call("add_to_cart", dish_id=extra["id"], say="And one more.")
    reply, _ = await chat.send("my usual and that", {**USUAL, "dishes": [extra["name"]]}, [add])
    assert "And one more." in reply and "Reply yes" in reply
    assert await chat.cart() == {usual["id"]: 1, extra["id"]: 1}


async def test_asking_what_the_usual_is_changes_nothing(new_chat):
    chat, d = await new_chat(), dish(max_price=300)
    await chat.buy(d)
    reply, _ = await chat.send("what's my usual?", {"intent": "other", "repeat": "usual"})
    assert f"That's 1 x {d['name']}" in reply and await chat.cart() == {}
    reply, _ = await chat.send("yes, two of them", {"agrees": True, "quantity": 2})
    assert "Reply yes" in reply and await chat.cart() == {d["id"]: 2}


async def test_the_same_means_the_cart_if_there_is_one(new_chat):
    chat, earlier = await new_chat(), dish(max_price=300)
    now = dish(max_price=300, other_than=earlier["restaurant_id"])
    await chat.buy(earlier)
    await chat.order_food(now)
    more = {"intent": "set_quantity", "repeat": "last", "quantity": 2}
    await chat.send("the same again", more)
    assert await chat.cart() == {now["id"]: 2}


async def test_asks_which_item_when_it_could_be_either(new_chat):
    chat = await new_chat()
    first = dish()
    second = next(
        d for d in DISHES if d["restaurant_id"] == first["restaurant_id"] and d["id"] != first["id"]
    )
    await chat.order_food(first)
    await chat.order_food(second)
    reply, _ = await chat.send(
        "make it two", {"intent": "set_quantity", "quantity": 2, "unclear_reference": True}
    )
    assert "Which one" in reply and first["name"] in reply and second["name"] in reply
    reply, _ = await chat.send(
        "the second", {"intent": "set_quantity", "quantity": 2, "refers_to": second["name"]}
    )
    assert f"2 x {second['name']}" in reply


async def test_says_whose_dish_it_is_if_two_restaurants_sell_it(new_chat):
    chat, first, second = await new_chat(), BY_ID["D0003"], BY_ID["D2107"]  # both Rava Upma
    assert first["name"] == second["name"]
    await chat.order_food(first)
    await chat.order_food(second)
    places = [RESTAURANTS[d["restaurant_id"]]["name"] for d in (first, second)]
    two = {"intent": "set_quantity", "quantity": 2, "refers_to": first["name"]}
    reply, _ = await chat.send(f"two of the {first['name']}", two)
    assert reply == f"Which one: {' or '.join(f'{first["name"]} from {p}' for p in places)}?"
    await chat.send(f"the one from {places[1]}", {**two, "restaurant": places[1]})
    assert await chat.cart() == {first["id"]: 1, second["id"]: 2}


# --- nothing fits, menus and choosing from a list ---

STRICT = {"diet": "jain", "allergens": ["soy", "peanut", "egg"]}
BY_ID = {d["id"]: d for d in DISHES}


def listed(reply):
    """The numbered lines of a reply."""
    return [line for line in reply.splitlines() if line[:1].isdigit()]


async def test_says_why_and_offers_dishes_they_can_have(new_chat):
    chat = await new_chat(**STRICT)
    chat.model.prompts.clear()
    order = {"intent": "order", "dishes": ["butter chicken"]}
    reply, _ = await chat.send("what about butter chicken", order)
    assert reply.startswith("There is butter chicken here, but it doesn't fit your Jain diet.")
    assert reply.endswith("Which one would you like?") and reply.count("?") == 1
    assert len(listed(reply)) == 3 and all(" from " in x and ": Rs " in x for x in listed(reply))
    assert await chat.cart() == {}

    second = listed(reply)[1]
    reply, _ = await chat.send("2")
    [dish_id] = await chat.cart()
    # Taking one they already have leaves the cart as it is.
    await chat.send("make it two", {"intent": "set_quantity", "quantity": 2})
    await chat.send("what about butter chicken", order)
    await chat.send("2")
    assert await chat.cart() == {dish_id: 2}
    assert second.startswith(f"2. {BY_ID[dish_id]['name']} from ") and "Reply yes" in reply
    assert BY_ID[dish_id]["jain_friendly"] and not BY_ID[dish_id]["allergens"].count("soy")
    assert chat.model.prompts == []  # code did all of it
    assert await chat.orders() == []


@pytest.mark.parametrize(
    "profile, asked, why",
    [
        # Nobody sells it, but the reason that matters is the diet.
        (STRICT, {"dishes": ["chicken 65"]}, "There is other chicken here, but it doesn't fit"),
        (STRICT, {"cuisine": "Chinese"}, "There is Chinese food here, but it doesn't fit"),
        ({"allergens": ["soy"]}, {"cuisine": "Chinese"}, "isn't safe for you: it has soy"),
        # There is some for others within the limit, or there is none for anyone.
        (
            STRICT,
            {"spice": "spicy", "max_total": 300},
            "There is spicy food under Rs 300 here, but it doesn't fit your Jain diet. You can",
        ),
        ({}, {"dishes": ["biryani"], "max_total": 20}, "There's no biryani at any open restaurant"),
        ({}, {"dishes": ["dosa"], "max_total": 20}, "There's no dosa under Rs 20 here."),
        (
            {},
            {"dishes": ["dosa"], "max_total": 40, "quantity": 2},
            "There's no dosa under Rs 40 for 2 here.",
        ),
        ({}, {"dishes": ["pizza"]}, "There's no pizza at any open restaurant in Bengaluru."),
        ({}, {"restaurant": "Pizza Place"}, "can't find a restaurant called Pizza Place"),
        (
            {},
            {"restaurant": "Chaat Hub", "max_total": 200},
            "There's no food at Chaat Hub 1 under Rs 200.",
        ),
    ],
)
async def test_the_reason_is_the_one_that_matters(new_chat, profile, asked, why):
    chat = await new_chat(**profile)
    reply, _ = await chat.send("get me that", {"intent": "order", **asked})
    assert why in reply and listed(reply)


@pytest.mark.parametrize("intent", ["order", "edit", "other"])
async def test_a_full_cart_does_not_get_a_dish_nobody_asked_for(new_chat, intent):
    chat, d = await new_chat(**STRICT), dish(jain_friendly=True, without="soy", max_price=400)
    await chat.order_food(d)
    chat.model.prompts.clear()
    wanted = {"intent": intent, "dishes": ["chicken 65"]}
    searches = chat.model.call("search_restaurants", query="chicken 65")
    reply, events = await chat.send("i need chicken 65", wanted, [searches] * 2)
    assert "There is other chicken here, but it doesn't fit your Jain diet." in reply
    assert len(listed(reply)) == 3 and await chat.cart() == {d["id"]: 1}
    assert events[-1]["awaiting_confirmation"] is False
    assert chat.model.prompts == []


async def test_goes_back_to_the_order_when_there_is_nothing_like_it(new_chat):
    chat, d = await new_chat(city="Chennai"), dish(city="Chennai", max_price=400)
    await chat.order_food(d)
    for request in ({"intent": "menu", "cuisine": "Desserts"}, {"intent": "other"}):
        reply, events = await chat.send(
            "anything sweet to go with it?", request | {"dishes": ["sweet"]}
        )
        assert reply.startswith("There's no dessert at any open restaurant in Chennai. Your order")
        assert f"1 x {d['name']}" in reply and events[-1]["awaiting_confirmation"] is True
    await chat.send("yes")
    assert len(await chat.orders()) == 1


async def test_a_named_restaurant_that_cannot_serve_it(new_chat):
    chat = await new_chat(diet="nonveg")
    chat.model.prompts.clear()
    place = RESTAURANTS[dish()["restaurant_id"]]
    menu = {d["name"].split(" (")[0] for d in DISHES if d["restaurant_id"] == place["id"]}
    other = next(
        d["name"].split(" (")[0]
        for d in DISHES
        if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
        and RESTAURANTS[d["restaurant_id"]]["is_open"]
        and d["name"].split(" (")[0] not in menu
    )
    order = {"intent": "order", "dishes": [other], "restaurant": place["name"]}
    reply, _ = await chat.send("that from there", order)
    assert reply.startswith(f"There's no {other} at {place['name']} that suits you. You can have:")
    assert all(other in line and place["name"] not in line for line in listed(reply))

    closed = next(r for r in RESTAURANTS.values() if r["city"] == "Bengaluru" and not r["is_open"])
    order["restaurant"] = closed["name"]
    reply, _ = await chat.send("that from there", order)
    assert reply.startswith(f"{closed['name']} is closed right now. You can have:")
    assert chat.model.prompts == [] and await chat.cart() == {}


async def test_the_best_rated_restaurant_is_not_a_name(new_chat):
    chat = await new_chat()
    order = {"intent": "order", "restaurant": "best rated restuarent", "dishes": ["dosa"]}
    _, events = await chat.send("a dosa from the best rated restuarent", order)
    assert [c["args"].get("query") for c in tool_calls(events, "search_restaurants")] == ["dosa"]
    # It says enough to go on, even if the model thinks it doesn't.
    chat.model.prompts.clear()
    order |= {"dishes": [], "has_food_signal": False}
    await chat.send("order from the best rated restuarent", order)
    assert chat.model.prompts
    assert not is_a_name("the nearest place") and is_a_name("Best Biryani 12")


async def test_something_light_does_not_need_a_healthy_restaurant(new_chat):
    chat = await new_chat()  # there is none in Bengaluru
    await chat.send("a light dinner for two", {"intent": "order", "cuisine": "Healthy"})
    none, mild = chat.model.results[:2]
    assert none.startswith("NOTHING_FITS: There's no Healthy restaurant open in Bengaluru,")
    dishes = [d for r in json.loads(mild)["restaurants"] for d in r["matching_dishes"]]
    assert dishes and all(d["spice_level"] <= 2 for d in dishes)


async def test_what_it_offers_is_close_and_within_the_limits(new_chat):
    chat = await new_chat(city="Chennai", allergens=["egg"])
    reply, _ = await chat.send(
        "two egg fried rice under 500",
        {"intent": "order", "dishes": ["egg fried rice"], "quantity": 2, "max_total": 500},
    )
    first = listed(reply)[0]
    assert first.startswith("1. 2 x ") and "Fried Rice" in first and "Egg" not in first
    reply, _ = await chat.send("ok suggest any")  # leaves it to Genie: the first
    [(dish_id, quantity)] = (await chat.cart()).items()
    assert "Fried Rice" in BY_ID[dish_id]["name"] and quantity == 2
    assert 2 * BY_ID[dish_id]["price"] <= 500 and "Reply yes" in reply


async def test_says_so_when_nothing_at_all_is_within_the_limit(new_chat):
    chat = await new_chat()
    chat.model.prompts.clear()
    reply, events = await chat.send(
        "a dessert under 20", {"intent": "order", "cuisine": "Desserts", "max_total": 20}
    )
    assert reply.startswith(
        "There's no dessert under Rs 20 here. The closest dishes for you, all over your limit:\n"
        "1. Fruit Custard from "
    )
    assert not chat.model.prompts  # code can say this without asking the model
    assert events[-1]["awaiting_confirmation"] is False and await chat.cart() == {}
    # They know the price, so taking one lifts the limit. It used to ask about a higher limit, and
    # to say the same again after "yes".
    reply, events = await chat.send("yes")
    [dish_id] = await chat.cart()
    assert BY_ID[dish_id]["name"] == "Fruit Custard" and BY_ID[dish_id]["price"] > 20
    assert events[-1]["awaiting_confirmation"] is True and await chat.orders() == []
    await chat.send("make it two", {"intent": "set_quantity", "quantity": 2})
    assert await chat.cart() == {dish_id: 2}

    chat = await new_chat(city="Hyderabad")  # where no restaurant sells desserts
    reply, _ = await chat.send(
        "a dessert under 20", {"intent": "order", "cuisine": "Desserts", "max_total": 20}
    )
    assert reply.startswith("There's no dessert restaurant open in Hyderabad, only Biryani,")
    assert "all over your limit" in reply and len(listed(reply)) == 3


async def test_a_limit_can_be_taken_back(new_chat):
    chat, dessert = await new_chat(), {"intent": "order", "cuisine": "Desserts", "max_total": 20}
    reply, _ = await chat.send("a dessert under 20", dessert)
    assert all("Rice" not in line for line in listed(reply))  # nothing that is no dessert
    # It still knows what they want, whatever the model makes of these words.
    await chat.send("any price is ok", {"intent": "unclear"})
    found = json.loads(chat.model.results[0])["restaurants"]
    assert found and {r["cuisine"] for r in found} == {"Desserts"}
    assert "max_total" not in str(chat.model.prompts[-1][0].content).split("Limits, which")[1]
    # The model may repeat an old limit. What they write counts.
    await chat.send("a dessert under 20", dessert)
    dosa = {"intent": "order", "dishes": ["dosa"], "max_total": 20}
    reply, _ = await chat.send("a dosa, price doesn't matter", dosa)
    assert "under Rs 20" not in reply
    reply, _ = await chat.send("no limit it to 20", dosa)  # with a comma missing
    assert reply.startswith("There's no dosa under Rs 20 here.")

    chat = await new_chat(**STRICT)
    menu = {"intent": "menu"}
    reply, _ = await chat.send("menu under 100 in 45 minutes", menu | {"max_eta_minutes": 45})
    assert reply.startswith("Under Rs 100 and within 45 minutes, you can have:")
    assert reply.endswith('To see more, say "no limit".\nWould you like it?')
    for reading in (menu, {"intent": "unclear"}, {"intent": "order"}):  # models disagree
        everything, _ = await chat.send("no limit", reading)
        assert everything.startswith("You can have:") and len(listed(everything)) == 7
        assert "no limit" not in everything
        await chat.send("menu under 100", menu)


async def test_no_limit_brings_back_an_order_that_was_over_it(new_chat):
    chat, d = await new_chat(), dish(max_price=400)
    await chat.order_food(d)
    over = d["price"] - 1
    reply, _ = await chat.send(f"my limit is {over}", {"intent": "other", "max_total": over})
    assert f"over your limit of Rs {over}" in reply
    reply, events = await chat.send("no limit", {"intent": "unclear"})
    assert events[-1]["awaiting_confirmation"] is True and f"Total Rs {d['price']}" in reply


async def test_no_limit_repeats_only_a_search(new_chat):
    chat, d = await new_chat(), dish(max_price=300)
    await chat.order_food(d)
    await chat.send("no limit")
    assert await chat.cart() == {d["id"]: 1}  # not added again
    await chat.send("order it", {"intent": "checkout"})
    await chat.send("yes")
    await chat.send("cancel my order", {"intent": "cancel"})
    reply, events = await chat.send("no limit")
    assert not tool_calls(events, "cancel_order") and listed(reply)  # a menu


async def test_says_why_a_restaurant_has_nothing_for_them(new_chat):
    chat = await new_chat()
    menu = {"intent": "menu", "restaurant": "Chaat Hub 1", "max_total": 200}
    reply, _ = await chat.send("menu of Chaat Hub 1 under 200", menu)
    assert reply.startswith("There's no food at Chaat Hub 1 under Rs 200. You can have:\n1. ")
    assert len(listed(reply)) == 3


async def test_a_dish_can_be_chosen_in_words(new_chat):
    chat = await new_chat(**STRICT)
    order = {"intent": "order", "dishes": ["butter chicken"]}
    reply, _ = await chat.send("butter chicken", order)
    third = listed(reply)[2]
    name = third.removeprefix("3. ").split(" (")[0].split(" from ")[0]
    # A question about it isn't a choice.
    await chat.send("does that have dairy?", {"intent": "other", "dishes": [name]})
    assert await chat.cart() == {}

    await chat.send("butter chicken", order)
    await chat.send("two of the last", {"intent": "order", "dishes": [name], "quantity": 2})
    [(dish_id, quantity)] = (await chat.cart()).items()
    assert third.startswith(f"3. {BY_ID[dish_id]['name']} from ") and quantity == 2


async def test_shows_a_restaurants_menu_with_prices(new_chat):
    chat = await new_chat(**STRICT)
    chat.model.prompts.clear()
    place = next(r for r in RESTAURANTS.values() if r["name"] == "Tadka Cafe 73")
    dishes = [d for d in DISHES if d["restaurant_id"] == place["id"]]
    fine = [
        d
        for d in dishes
        if d["jain_friendly"] and not {"soy", "peanut", "egg"} & set(d["allergens"])
    ]
    ask = {"intent": "menu", "restaurant": "Tadka Cafe 73"}
    reply, _ = await chat.send("give me the menu of Tadka Cafe 73", ask)
    assert reply.startswith("Tadka Cafe 73 has:")
    assert len(listed(reply)) == len({d["name"].split(" (")[0] for d in fine})
    assert f"Its other {len(dishes) - len(fine)} dishes don't fit your diet, allergies" in reply
    assert await chat.cart() == {} and chat.model.prompts == []

    # "The menu" is the one of the place they were just shown.
    reply, _ = await chat.send("menue", {"intent": "menu"})
    assert reply.startswith("Tadka Cafe 73 has:")
    # If they ask for others, or out of nowhere, it is what they can have anywhere.
    reply, _ = await chat.send("what else is there?", {"intent": "menu"})
    assert reply.startswith("You can have:") and len(listed(reply)) >= 5
    sweet = [any(x in line for x in ("Rasmalai", "Custard")) for line in listed(reply)]
    assert any(sweet) and sweet == sorted(sweet)  # meals first
    chat.conversation = None
    assert (await chat.send("menue", {"intent": "menu"}))[0] == reply
    assert looks_elsewhere("aur kya hai?") and not looks_elsewhere("ok give me menue")
    assert not looks_elsewhere("what else do they have?")

    reply, _ = await chat.send("which restuarents are there", {"intent": "menu"})
    assert reply.startswith("The best dish for you at each restaurant:")
    places = [line.split(" from ")[1].split(":")[0] for line in listed(reply)]
    assert len(set(places)) == len(places) == 8


async def test_the_menu_is_of_the_restaurant_in_the_cart_if_it_is_only_one(new_chat):
    chat, first = await new_chat(), dish(max_price=300)
    await chat.order_food(first)
    reply, _ = await chat.send("give me the menu", {"intent": "menu"})
    assert reply.startswith(f"{RESTAURANTS[first['restaurant_id']]['name']} has:")
    await chat.order_food(dish(max_price=300, other_than=first["restaurant_id"]))
    reply, _ = await chat.send("give me the menu", {"intent": "menu"})
    assert reply.startswith("You can have:")


async def test_a_menu_keeps_to_the_limit(new_chat):
    chat = await new_chat()
    for ask, place in [("menu of Chaat Hub 1 under 300", "Chaat Hub 1"), ("what else?", None)]:
        reply, _ = await chat.send(ask, {"intent": "menu", "restaurant": place})
        prices = [int(line.split("Rs ")[1].split(",")[0]) for line in listed(reply)]
        assert prices and max(prices) <= 300
    assert len(prices) == 8 and "There is more" in reply


VEG_TYPES = {d["name"]: d["veg_type"] for d in DISHES}


def veg_types(reply):
    """Which of veg, egg and nonveg the dishes of a list are."""
    names = [line.split(". ", 1)[1].split(" from ")[0].split(": ")[0] for line in listed(reply)]
    return {VEG_TYPES[name] for name in names}


@pytest.mark.parametrize(
    "reading",
    [
        {"intent": "menu"},  # what the model made of it when a user found this
        {"intent": "menu", "diet": "veg"},  # there is a "veg" in it
        {"intent": "menu", "dishes": ["non veg"]},
        {"intent": "menu", "cuisine": "Non-Veg"},
    ],
)
async def test_asking_for_non_veg_lists_nothing_else(new_chat, reading):
    chat = await new_chat(allergens=["soy", "peanut", "egg"])
    # They can have both, so a menu has both. Asked for non-veg, it doesn't.
    reply, _ = await chat.send("menu", {"intent": "menu"})
    assert veg_types(reply) == {"veg", "nonveg"}
    reply, _ = await chat.send("find me some non veg prefference", reading)
    assert veg_types(reply) == {"nonveg"} and len(listed(reply)) == 3
    assert reply.startswith("You can have these non-veg dishes:")


async def test_the_model_can_only_pick_non_veg_when_asked_for_it(new_chat):
    chat, veg = await new_chat(), dish(veg_type="veg")
    await chat.send(
        "order something non veg",
        {"intent": "order"},
        [
            chat.model.call("search_restaurants", limit=30),
            chat.model.call("get_menu", restaurant_id=dish(veg_type="nonveg")["restaurant_id"]),
            chat.model.call("add_to_cart", dish_id=veg["id"]),
        ],
    )
    first_look, found, menu, refusal = chat.model.results
    hits = json.loads(first_look)["restaurants"] + json.loads(found)["restaurants"]
    shown = [d for hit in hits for d in hit["matching_dishes"]]
    for dishes in (shown, json.loads(menu)["dishes"]):
        assert dishes and {d["veg_type"] for d in dishes} == {"nonveg"}
    assert "DIET_BLOCKED: The user asked for non-vegetarian food." in refusal
    assert await chat.cart() == {}


async def test_non_veg_still_counts_until_they_move_on(new_chat):
    chat, menu = await new_chat(), {"intent": "menu"}

    async def shown(message, **request):
        return veg_types((await chat.send(message, menu | request))[0])

    assert await shown("non veg please") == {"nonveg"}
    assert await shown("something cheaper", max_total=300) == {"nonveg"}
    assert await shown("anything else?") == {"nonveg"}
    assert await shown("hello") == set()  # which is not moving on
    assert await shown("anything cheaper?", max_total=250) == {"nonveg"}
    assert await shown("show me everything") > {"nonveg"}
    assert await shown("non veg please") == {"nonveg"}
    assert await shown("and a gulab jamun", dishes=["gulab jamun"]) == {"veg"}
    # A diet they asked for earlier is lifted by their own words, not by the model's guess.
    assert await shown("only veg today", diet="veg") == {"veg"}
    assert await shown("something nice", diet="nonveg") == {"veg"}
    assert await shown("is that non veg?", intent="other", diet="nonveg") == set()
    assert await shown("what else?") == {"veg"}
    assert await shown("non veg for my friend") == {"nonveg"}


async def test_non_veg_in_a_message_about_two_dishes(new_chat):
    chat = await new_chat(city="Chennai")  # which sells every kind of biryani
    both = {"intent": "order", "dishes": ["biryani", "masala dosa"]}
    await chat.send("a non veg biryani and a masala dosa", both)
    biryani, dosa = [
        {d["veg_type"] for hit in json.loads(result)["restaurants"] for d in hit["matching_dishes"]}
        for result in chat.model.results[:2]
    ]
    assert biryani == {"nonveg"} and dosa == {"veg"}


async def test_the_non_veg_dishes_of_one_restaurant(new_chat):
    chat = await new_chat()
    menus = {}
    for d in DISHES:
        if RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru":
            menus.setdefault(d["restaurant_id"], set()).add(d["veg_type"])
    with_it = next(r for r, types in menus.items() if types == {"veg", "egg", "nonveg"})
    without = next(r for r, types in menus.items() if "nonveg" not in types)
    for place in (RESTAURANTS[with_it], RESTAURANTS[without]):
        assert place["is_open"]
        ask = {"intent": "menu", "restaurant": place["name"]}
        reply, _ = await chat.send(f"non veg menu of {place['name']}", ask)
        assert veg_types(reply) == {"nonveg"}
        if place["id"] == with_it:
            assert reply.startswith(f"{place['name']} has these non-veg dishes:")
        else:
            assert reply.startswith(f"There's no non-veg food at {place['name']}. You can have:")


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian"])
async def test_asking_for_non_veg_does_not_get_past_the_profile(new_chat, diet):
    chat = await new_chat(diet=diet)
    reply, _ = await chat.send("find me some non veg", {"intent": "menu"})
    name = {"veg": "vegetarian", "jain": "Jain"}.get(diet, diet)
    assert reply.startswith(f"There is non-veg food here, but it doesn't fit your {name} diet.")
    assert listed(reply) and "nonveg" not in veg_types(reply)
    # It isn't told the same again.
    reply, _ = await chat.send("anything else?", {"intent": "menu"})
    assert reply.startswith("You can have:") and "nonveg" not in veg_types(reply)


async def test_a_dish_from_the_list_goes_with_one_from_another_restaurant(new_chat):
    chat, d = await new_chat(**STRICT), dish(jain_friendly=True, without="soy", max_price=400)
    await chat.order_food(d)
    ask = {"intent": "order", "dishes": ["butter chicken"]}
    reply, _ = await chat.send("butter chicken", ask)
    number = next(i for i, x in enumerate(listed(reply), 1) if "Chaat Hub 1:" not in x)
    reply, events = await chat.send(str(number))
    [first, second] = [BY_ID[dish_id] for dish_id in await chat.cart()]
    assert first == d and second["restaurant_id"] != d["restaurant_id"]
    assert f"Total Rs {first['price'] + second['price']}," in reply and "Reply yes" in reply
    assert events[-1]["awaiting_confirmation"] is True


async def test_a_message_without_meaning_does_not_repeat_the_last_request(new_chat):
    chat = await new_chat()
    reply, events = await chat.send("asdf", {"intent": "unclear", "dishes": ["chicken 65"]})
    assert "didn't understand" in reply and reply.count("?") == 1
    assert not tool_calls(events, "search_restaurants")


async def test_it_adds_what_was_ordered_instead_of_asking_whether_to(new_chat):
    chat, d = await new_chat(), dish(max_price=300)
    asks = chat.model.call("reply", text=f"How about {d['name']}? Shall I add it?")
    adds = chat.model.call("add_to_cart", dish_id=d["id"], say="A good pick.")
    order = {"intent": "order", "dishes": [d["name"]]}
    reply, _ = await chat.send("a light dinner", order, [asks, adds])
    assert reply.startswith("A good pick.") and "Reply yes" in reply
    assert "NOT_ADDED" in chat.model.results[-1]
    # A question may be answered with a suggestion, and so may a model that insists.
    for message, answers in [("what do you recommend?", [asks]), ("a snack", [asks, asks])]:
        chat = await new_chat()
        reply, _ = await chat.send(message, order, answers)
        assert reply.endswith("Shall I add it?") and await chat.cart() == {}


@pytest.mark.parametrize(
    "message, count, picked",
    [
        *[("2", 3, 1), ("no. 3", 3, 2), ("the second one", 3, 1), ("dusra wala", 3, 1)],
        *[("yes", 3, 0), ("ok suggest any", 3, 0), ("anyting ", 3, 0), ("kuch bhi", 3, 0)],
        *[("4", 3, None), ("two", 3, None), ("any chinese", 3, None), ("hu", 3, None)],
        ("2", 1, None),  # of a single dish, that is how many
    ],
)
def test_short_answers_pick_from_a_list(message, count, picked):
    assert choice(message, count) == picked


async def test_swaps_a_dish_in_one_step(new_chat):
    chat = await new_chat()
    old = dish()
    new = next(
        d for d in DISHES if d["restaurant_id"] == old["restaurant_id"] and d["name"] != old["name"]
    )
    await chat.order_food(old)
    reply, _ = await chat.send(
        "swap it for something else",
        {"intent": "edit"},
        [chat.model.call("add_to_cart", dish_id=new["id"], replace_dish_id=old["id"])],
    )
    assert new["name"] in reply
    assert [i["dish_id"] for i in (await chat.get("/api/cart"))["items"]] == [new["id"]]


async def test_questions_about_the_cart_are_answered_from_the_data(new_chat):
    chat = await new_chat()
    d = dish(allergen="tree_nut")
    await chat.order_food(d)
    await chat.send("does it have nuts?")
    prompt = chat.model.prompts[-1][0].content
    cart = json.loads(prompt.partition("while answering this message: ")[2].splitlines()[0])
    [item] = cart["items"]
    assert (item["allergens"], item["spice_level"]) == (d["allergens"], d["spice_level"])
    assert cart["eta_minutes"]
    assert "Central Bengaluru" not in prompt  # the model has no use for the address


async def test_a_question_never_changes_the_cart(new_chat):
    chat = await new_chat()
    d = dish(max_price=300)
    await chat.order_food(d)
    doubling = chat.model.call("add_to_cart", dish_id=d["id"], quantity=2, mode="set")
    answer = chat.model.call("reply", text="Two would be cheap.")
    reply, events = await chat.send("how much are two?", {"intent": "other"}, [doubling, answer])
    assert "add_to_cart" not in chat.model.offered and "get_menu" in chat.model.offered
    assert not tool_calls(events, "add_to_cart")
    assert reply == "Two would be cheap."
    assert [i["quantity"] for i in (await chat.get("/api/cart"))["items"]] == [1]


async def test_a_price_question_is_not_a_change_even_if_the_model_says_so(new_chat):
    chat = await new_chat()
    d = dish()
    await chat.order_food(d)
    _, events = await chat.send(
        "How much would two of those be?", {"intent": "set_quantity", "quantity": 2}
    )
    assert "add_to_cart" not in chat.model.offered and not tool_calls(events, "add_to_cart")
    assert (await chat.get("/api/cart"))["items"][0]["quantity"] == 1


@pytest.mark.parametrize(
    "message, question",
    [
        ("ok, how many can I get for 500?", True),
        ("what's the total for three?", True),
        ("does it come with rice?", True),
        ("how about two?", False),
        ("make it two", False),
        ("two of whatever is good", False),
        ("do ka kitna hoga?", True),
        ("do kar do", False),
    ],
)
def test_recognises_a_question_about_the_order(message, question):
    assert is_question(message) == question


async def test_a_new_limit_brings_the_order_back(new_chat):
    chat = await new_chat()
    d = dish(min_price=301, max_price=400)
    reply, _ = await chat.order_food(d, message="dinner under 300 please")
    assert "over your limit" in reply
    reply, _ = await chat.send("ok, my limit is 500 then", {"intent": "other", "max_total": 500})
    assert d["name"] in reply and "Reply yes" in reply


async def test_no_thanks_never_changes_the_cart(new_chat):
    chat = await new_chat()
    reply, events = await chat.send("No, thanks!", {"intent": "order"})
    assert reply == "Okay. What would you like instead?"
    assert events[-1]["usage"] == {}  # code knows a plain no, so it is answered at once

    d = dish(max_price=300)
    await chat.order_food(d)
    await chat.send("do you have anything sweet?")  # so no order is waiting for a yes
    removing = chat.model.call("add_to_cart", dish_id=d["id"], quantity=0, mode="set")
    reply, events = await chat.send("no, I'm full", {"intent": "decline"}, [removing])
    assert "Your cart is as it was" in reply
    assert not tool_calls(events, "add_to_cart")
    assert [i["dish_id"] for i in (await chat.get("/api/cart"))["items"]] == [d["id"]]


async def test_empties_the_cart_when_asked(new_chat):
    chat = await new_chat()
    first = dish()
    second = next(
        d for d in DISHES if d["restaurant_id"] == first["restaurant_id"] and d["id"] != first["id"]
    )
    await chat.order_food(first)
    await chat.order_food(second)
    reply, _ = await chat.send("empty my cart", {"intent": "empty_cart"})
    assert reply == "Your cart is empty now. What would you like?"
    assert (await chat.get("/api/cart"))["items"] == []


async def test_saying_no_then_tracking_and_cancelling(new_chat):
    chat = await new_chat()
    await chat.order_food(dish(max_price=300))
    reply, events = await chat.send("cancel that", {"intent": "cancel"})
    assert "haven't placed" in reply and not tool_calls(events, "cancel_order")

    await chat.send("actually go ahead", {"intent": "checkout"})
    await chat.send("yes")
    reply, _ = await chat.send("where is it?", {"intent": "track"})
    assert "PLACED" in reply
    reply, _ = await chat.send("cancel my order", {"intent": "cancel"})
    assert "CANCELLED" in reply


async def test_chat_needs_a_login_and_conversations_are_private(genie_server, new_chat):
    mine, theirs = await new_chat(), await new_chat()
    await mine.send("hello")
    theirs.app.state.rate_limits.clear()
    body = {"message": "what did they say?", "conversation_id": mine.conversation}
    assert (await theirs.post("/api/chat", json=body)).status_code == 404
    mine.token = "nope"
    assert (await mine.post("/api/chat", json=body)).status_code == 401


async def test_chat_says_so_when_no_model_is_configured(server_url, new_token):
    async with httpx.AsyncClient() as http:
        response = await http.post(
            f"{server_url}/api/chat",
            json={"message": "hi"},
            headers={"Authorization": f"Bearer {await new_token()}"},
        )
    assert response.status_code == 503


async def test_a_failed_turn_cancels_the_waiting_preview(new_chat, monkeypatch):
    chat = await new_chat()
    await chat.order_food(dish(max_price=300))

    async def broken(system, conversation):
        raise RuntimeError("model is down")

    monkeypatch.setattr(chat.model, "understand", broken)
    chat.app.state.rate_limits.clear()
    body = {"message": "make it three", "conversation_id": chat.conversation}
    assert "couldn't finish" in (await chat.post("/api/chat", json=body)).text
    monkeypatch.undo()

    await chat.send("yes", {"intent": "checkout"})
    assert await chat.orders() == []


async def test_busy_models_ask_the_user_to_wait(new_chat, monkeypatch):
    chat = await new_chat()

    async def busy(system, conversation):
        raise AllModelsBusy

    monkeypatch.setattr(chat.model, "understand", busy)
    chat.app.state.rate_limits.clear()
    reply = (await chat.post("/api/chat", json={"message": "biryani"})).text
    assert '"code": "MODEL_BUSY"' in reply and "try again in a minute" in reply


async def test_a_cart_changed_after_the_preview_is_shown_again_not_ordered(new_chat):
    chat = await new_chat()
    d = dish(max_price=300)
    await chat.order_food(d)
    change = {"dish_id": d["id"], "quantity": 3, "mode": "set"}
    assert (await chat.post("/api/cart/items", json=change)).status_code == 200
    reply, _ = await chat.send("yes")
    assert "here it is again" in reply and f"3 x {d['name']}" in reply
    assert await chat.orders() == []
    await chat.send("yes")
    assert [o["total"] for o in await chat.orders()] == [3 * d["price"]]


# --- what the web app needs besides the text ---


def dish_lists(events):
    return [e for e in events if e["type"] == "dishes"]


async def test_a_list_of_dishes_also_comes_as_data(new_chat):
    chat = await new_chat()
    menu = {"intent": "menu", "max_total": 300, "new_allergens": ["dairy"]}
    reply, events = await chat.send("menu under 300, no dairy", menu)
    [shown] = dish_lists(events)
    assert reply.splitlines()[0] == shown["heading"] and shown["ending"] in reply
    assert len(shown["dishes"]) == len(listed(reply)) > 3
    for line, d in zip(listed(reply), shown["dishes"], strict=True):
        assert f"{d['name']} from {d['restaurant_name']}: Rs {d['price']}, about" in line
        assert d["veg_type"] == BY_ID[d["id"]]["veg_type"] and d["over_limit"] is False
        # Only what a card shows. A restaurant's own description never leaves the database.
        assert set(d) == {
            *("id", "name", "price", "veg_type", "spice_level", "eta_minutes"),
            *("restaurant_id", "restaurant_name", "over_limit", "cuisine", "city", "distance_km"),
            *("jain_friendly", "allergens", "rating", "prep_minutes", "closes_at"),
        }
    # The page knows a list is coming before its text does.
    kinds = [e["type"] for e in events]
    assert kinds.index("dishes") == kinds.index("token") - 1


async def test_a_dish_added_from_the_list_keeps_what_was_said_in_the_chat(new_chat):
    chat = await new_chat()
    menu = {"intent": "menu", "max_total": 300, "new_allergens": ["dairy"], "quantity": 2}
    _, events = await chat.send("menu under 300 for two, no dairy", menu)
    [shown] = dish_lists(events)
    assert (shown["quantity"], shown["max_total"]) == (2, 300)
    assert shown["exclude_allergens"] == ["dairy"]

    change = {k: shown[k] for k in ("quantity", "max_total", "exclude_allergens")}
    change |= {"dish_id": shown["dishes"][0]["id"], "mode": "set"}
    cart = (await chat.post("/api/cart/items", json=change)).json()
    assert [item["quantity"] for item in cart["items"]] == [2]
    assert cart["limits"]["allergens"] == ["dairy"] and cart["limits"]["max_total"] == 300
    unsafe = {**change, "dish_id": dish(allergen="dairy")["id"]}
    assert (await chat.post("/api/cart/items", json=unsafe)).json()["code"] == "ALLERGEN_BLOCKED"


async def test_no_list_no_data(new_chat):
    chat = await new_chat()
    _, events = await chat.order_food(dish(max_price=300))
    assert dish_lists(events) == []


@pytest.mark.parametrize("message", ["checkout", "Check out!", "review my order"])
async def test_checkout_needs_no_model_but_still_a_preview_and_a_yes(new_chat, message):
    chat, d = await new_chat(), dish(max_price=300)
    reply, events = await chat.send(message)
    assert reply == "Your cart is empty. What would you like?"

    await chat.post("/api/cart/items", json={"dish_id": d["id"]})
    reply, events = await chat.send(message)
    assert events[-1]["usage"] == {} and events[-1]["awaiting_confirmation"] is True
    assert tool_calls(events, "preview_order") and f"1 x {d['name']}" in reply
    assert await chat.orders() == []
    await chat.send("yes")
    assert len(await chat.orders()) == 1


async def test_checkout_without_the_limit_said_earlier(new_chat):
    chat, d = await new_chat(), dish(min_price=200, max_price=400)
    await chat.send("menu under 100", {"intent": "menu", "max_total": 100})
    await chat.post("/api/cart/items", json={"dish_id": d["id"]})
    reply, events = await chat.send("checkout")
    assert "over your limit of Rs 100" in reply and not events[-1]["awaiting_confirmation"]
    reply, events = await chat.send("checkout, no limit")
    assert events[-1]["usage"] == {} and events[-1]["awaiting_confirmation"] is True
    assert f"Total Rs {d['price']}" in reply


async def test_no_limit_does_not_come_back_for_a_new_cart(new_chat):
    chat, d = await new_chat(), dish(min_price=200, max_price=400)
    add = {"dish_id": d["id"], "quantity": 1, "mode": "set"}
    await chat.send("menu under 100", {"intent": "menu", "max_total": 100})
    await chat.post("/api/cart/items", json={**add, "max_total": 1_000_000})
    await chat.send("checkout, no limit")
    emptied = await chat.post("/api/cart/items", json={**add, "quantity": 0})
    assert emptied.json()["limits"]["max_total"] is None
    await chat.post("/api/cart/items", json=add)
    reply, events = await chat.send("checkout")
    assert events[-1]["awaiting_confirmation"] is True
    assert (await chat.get("/api/cart"))["limits"]["max_total"] is None  # not switched off again


@pytest.mark.parametrize(
    "message, plain",
    [
        ("Checkout", True),
        ("no limit, checkout", True),
        ("checkout and add a coke", False),
        ("don't checkout", False),
        ("check out Chaat Hub 1", False),
        ("review", False),
    ],
)
def test_only_a_plain_checkout_is_read_in_code(message, plain):
    assert is_checkout(message) is plain


async def test_says_when_a_yes_or_no_is_enough(new_chat):
    async def asked(chat, *turn):
        reply, events = await chat.send(*turn)
        assert events[-1]["type"] == "done"
        return reply, events[-1]["yes_or_no"]

    chat = await new_chat(**STRICT)
    order = {"intent": "order", "dishes": ["butter chicken"]}
    reply, yes_or_no = await asked(chat, "butter chicken", order)
    assert "Which one" in reply and not yes_or_no

    # A preview has buttons of its own.
    reply, yes_or_no = await asked(chat, "1")
    assert "Reply yes" in reply and not yes_or_no
    reply, yes_or_no = await asked(chat, "no")
    assert "haven't placed" in reply and not yes_or_no

    chat = await new_chat(**STRICT)
    menu = {"intent": "menu", "max_eta_minutes": 45}
    reply, yes_or_no = await asked(chat, "menu under 100 in 45 minutes", menu)
    assert reply.endswith("Would you like it?") and yes_or_no

    chat = await new_chat()
    place = {"intent": "order", "restaurant": "Chat Hubb 1", "dishes": ["dosa"]}
    reply, yes_or_no = await asked(chat, "a dosa from Chat Hubb 1", place)
    assert "Did you mean Chaat Hub 1?" in reply and yes_or_no
    reply, yes_or_no = await asked(chat, "hmm", {"intent": "unclear"})
    assert "didn't understand" in reply and not yes_or_no


async def test_a_diet_they_asked_for_earlier_is_a_yes_or_no_question(new_chat):
    chat = await new_chat()
    await chat.send("something veg", {"intent": "menu", "diet": "veg"})
    reply, events = await chat.send(
        "a chettinad chicken", {"intent": "order", "dishes": ["chettinad chicken"]}
    )
    assert "Would you like it after all?" in reply and events[-1]["yes_or_no"] is True


@pytest.mark.parametrize("named", [["dish under 200"], ["nice dish"], []])
async def test_find_me_a_dish_under_200_shows_dishes_and_leaves_the_order_alone(new_chat, named):
    """It said that there is no "dish under 200", and that the cart is over that limit."""
    chat = await new_chat(city="Pune")
    await chat.order_food(dish("Pune", min_price=300))
    before = await chat.cart()
    reading = {"intent": "order", "dishes": named, "max_total": 200}
    reply, events = await chat.send("find me one nice dish under Rs 200", reading)
    [shown] = [e for e in events if e["type"] == "dishes"]
    assert shown["dishes"] and all(d["price"] <= 200 for d in shown["dishes"])
    assert "no dish" not in reply and "Your order so far" not in reply
    assert not tool_calls(events, "preview_order") and await chat.cart() == before


async def test_restaurants_are_listed_and_one_is_picked_without_a_model(new_chat):
    chat = await new_chat(**STRICT)
    reply, events = await chat.send("Show restaurants")
    assert events[-1]["usage"] == {} and "no minimum order" in reply
    [shown] = [e for e in events if e["type"] == "restaurants"]
    first = shown["restaurants"][0]
    assert {"name", "cuisine", "rating", "eta_minutes", "dish"} <= first.keys()

    reply, events = await chat.send(f"Show the menu of {first['name']}")
    assert events[-1]["usage"] == {} and f"{first['name']} has" in reply
    assert tool_calls(events, "get_menu")
    assert await chat.cart() == {}


async def test_a_number_picks_from_the_restaurants_just_shown(new_chat):
    chat = await new_chat()
    _, events = await chat.send("restaurants near me")
    [shown] = [e for e in events if e["type"] == "restaurants"]
    reply, events = await chat.send("2")
    assert events[-1]["usage"] == {}
    assert f"{shown['restaurants'][1]['name']} has" in reply
