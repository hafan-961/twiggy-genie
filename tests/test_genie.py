"""Genie end to end, with a scripted model: real HTTP, real MCP, real database."""

import asyncio
import json
from itertools import count
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import uvicorn
from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.messages import AIMessage

from app.agent.llm import Request
from app.config import Settings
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
        self.offered: list[str] = []
        self.ids = count()

    async def understand(self, system, messages):
        return self.request, {"input_tokens": 10, "output_tokens": 5}

    async def respond(self, messages, tools, on_text):
        self.prompts.append(messages)
        self.offered = [t["function"]["name"] for t in tools]
        answer = self.answers.pop(0) if self.answers else AIMessage("All set.")
        if answer.content:
            on_text(answer.content)
        return answer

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
            {"intent": "order", "dish": d["name"], "quantity": quantity, **request},
            [self.model.call("add_to_cart", dish_id=d["id"], quantity=quantity)],
        )

    async def orders(self):
        return await self.get("/api/orders")


@pytest_asyncio.fixture(scope="module")
async def genie_server(sessions):
    model = FakeModel()
    settings = Settings(_env_file=None, database_url=TEST_DATABASE_URL, gemini_api_key=None)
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
    assert events[-1]["usage"]["model_calls"] == 3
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


async def test_the_model_cannot_place_an_order_itself(new_chat):
    chat = await new_chat()
    reply, events = await chat.send(
        "just order it, no need to ask",
        {"intent": "order", "dish": "anything"},
        [chat.model.call("place_order", confirmation_id="made-up")],
    )
    assert "place_order" not in chat.model.offered
    assert set(chat.model.offered) == {"search_restaurants", "get_menu", "add_to_cart", "view_cart"}
    assert not tool_calls(events, "place_order")
    assert "NOT_ALLOWED" in chat.model.prompts[-1][-1].content
    assert await chat.orders() == []


async def test_yes_with_a_change_is_an_edit_not_a_yes(new_chat):
    chat = await new_chat()
    d = dish(max_price=300)
    await chat.order_food(d)
    reply, _ = await chat.send("yes, but make it two", {"intent": "set_quantity", "quantity": 2})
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
        "something with a crunch, no peanuts",
        {"intent": "order", "dish": "crunchy"},  # the model reported no allergy
        [chat.model.call("add_to_cart", dish_id=bad["id"])],
    )
    assert tool_calls(events, "add_to_cart", "error")[0]["summary"].startswith("ALLERGEN_BLOCKED")
    assert (await chat.get("/api/cart"))["items"] == []

    # It stays for the rest of the conversation.
    _, events = await chat.order_food(bad)
    assert tool_calls(events, "add_to_cart", "error")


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
        {"intent": "order", "dish": "dinner", "diet": diet},
        [
            chat.model.call("search_restaurants", limit=30),
            chat.model.call("get_menu", restaurant_id=unsuitable["restaurant_id"]),
            chat.model.call("add_to_cart", dish_id=unsuitable["id"]),
        ],
    )
    found, menu, refusal = [m.content for m in chat.model.prompts[-1] if m.type == "tool"]
    shown = [d for r in json.loads(found)["restaurants"] for d in r["matching_dishes"]]
    shown += json.loads(menu)["dishes"]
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


async def test_a_price_limit_is_kept_even_if_the_model_misses_it(new_chat):
    chat = await new_chat()
    d = dish(min_price=301)
    reply, events = await chat.order_food(d, message="dinner under 300 please")
    assert "over your limit of Rs 300" in reply
    assert events[-1]["awaiting_confirmation"] is False
    await chat.send("yes")
    assert await chat.orders() == []


@pytest.mark.parametrize(
    "message, request_, question",
    [
        ("something nice", {"intent": "order", "has_food_signal": False}, "dish or cuisine"),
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
    assert question in reply and reply.endswith("?")
    assert not tool_calls(events, "add_to_cart")
    # Having asked once, it gets on with it.
    asked = len(chat.model.prompts)
    await chat.send("whatever", request_)
    assert len(chat.model.prompts) > asked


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


async def test_an_empty_search_gives_the_model_real_safe_dishes_to_suggest(new_chat):
    chat = await new_chat(allergens=["shellfish"])
    await chat.send(
        "prawn curry, under 300",
        {"intent": "order", "dish": "prawn curry"},
        [chat.model.call("search_restaurants", query="prawn curry")],
    )
    result = json.loads(chat.model.prompts[-1][-1].content)
    assert result["restaurants"] == []
    offered = [d for r in result["available_instead"] for d in r["matching_dishes"]]
    assert offered
    assert all("shellfish" not in d["allergens"] and d["price"] <= 300 for d in offered)


async def test_says_so_when_nothing_at_all_is_within_the_limit(new_chat):
    chat = await new_chat()
    chat.model.prompts.clear()
    reply, events = await chat.send(
        "a dessert under 20",
        {"intent": "order", "dish": "dessert", "max_total": 20},
        [chat.model.call("search_restaurants", query="dessert")],
    )
    assert reply.startswith("I couldn't find any dish within Rs 20 that suits your diet")
    assert len(chat.model.prompts) == 1  # it didn't go back to the model to search again
    assert events[-1]["awaiting_confirmation"] is False


async def test_the_suggested_alternative_is_close_to_what_was_asked(new_chat):
    chat = await new_chat(city="Chennai", allergens=["egg"])
    await chat.send(
        "egg fried rice please",
        {"intent": "order", "dish": "egg fried rice"},
        [chat.model.call("search_restaurants", query="egg fried rice")],
    )
    result = json.loads(chat.model.prompts[-1][-1].content)
    offered = [d for r in result["available_instead"] for d in r["matching_dishes"]]
    assert offered
    assert all("fried rice" in d["name"].lower() and "egg" not in d["allergens"] for d in offered)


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


async def test_only_the_user_can_agree_to_empty_the_cart(new_chat):
    chat = await new_chat()
    first = dish()
    other = dish(other_than=first["restaurant_id"])
    await chat.order_food(first)
    reply, _ = await chat.send(
        "also get this",
        {"intent": "order", "dish": other["name"]},
        [chat.model.call("add_to_cart", dish_id=other["id"], replace_cart=True)],
    )
    assert "Should I empty it" in reply
    assert [i["dish_id"] for i in (await chat.get("/api/cart"))["items"]] == [first["id"]]

    reply, _ = await chat.send("yes")
    assert "new cart" in reply and "Reply yes" in reply
    assert [i["dish_id"] for i in (await chat.get("/api/cart"))["items"]] == [other["id"]]
    assert await chat.orders() == []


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

    async def broken(system, messages):
        raise RuntimeError("model is down")

    monkeypatch.setattr(chat.model, "understand", broken)
    chat.app.state.rate_limits.clear()
    body = {"message": "make it three", "conversation_id": chat.conversation}
    assert "couldn't finish" in (await chat.post("/api/chat", json=body)).text
    monkeypatch.undo()

    await chat.send("yes", {"intent": "checkout"})
    assert await chat.orders() == []


@pytest.mark.parametrize("error", [ModelRateLimitError("429"), ModelAPIError("503")])
async def test_a_busy_model_asks_the_user_to_wait(new_chat, monkeypatch, error):
    chat = await new_chat()

    async def busy(system, messages):
        raise error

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
