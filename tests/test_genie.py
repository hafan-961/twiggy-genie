"""Genie end to end, with a scripted model: real HTTP, real MCP, real database."""

import asyncio
import json
from itertools import count
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
import uvicorn
from langchain_core.messages import AIMessage

from app.agent.fallback import AllModelsBusy
from app.agent.graph import claims_a_change, is_question, is_vague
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


async def test_an_edit_starts_from_the_menu_of_the_cart_and_a_named_place_from_its_own(new_chat):
    chat = await new_chat()
    d = dish()
    await chat.order_food(d)
    _, events = await chat.send("something milder instead", {"intent": "edit", "spice": "mild"})
    assert tool_calls(events, "get_menu")[0]["args"] == {"restaurant_id": d["restaurant_id"]}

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
    assert all(json.loads(result)["restaurants"] for result in chat.model.results)

    # With something in the cart, its restaurant's menu comes first: one restaurant per cart.
    d = dish()
    await chat.order_food(d)
    _, events = await chat.send("and a dosa", {"intent": "order", "dishes": ["dosa"]})
    looked = [e["name"] for e in events if e["type"] == "tool" and e["status"] == "done"]
    assert looked == ["view_cart", "get_menu", "search_restaurants"]
    assert tool_calls(events, "get_menu")[0]["args"] == {"restaurant_id": d["restaurant_id"]}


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
        "something with a crunch, no peanuts",
        {"intent": "order", "dishes": ["crunchy"]},  # the model reported no allergy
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
    assert "over your limit of Rs 300" in reply and "tell me a higher limit" in reply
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
    assert question in reply and reply.endswith("?")
    assert not tool_calls(events, "add_to_cart")
    # Having asked once, it gets on with it.
    asked = len(chat.model.prompts)
    await chat.send("whatever", request_)
    assert len(chat.model.prompts) > asked


@pytest.mark.parametrize(
    "said", [{"diet": "jain"}, {"spice": "mild"}, {"max_total": 200}, {"max_eta_minutes": 40}]
)
async def test_acts_on_whatever_narrows_the_choice(new_chat, said):
    chat = await new_chat()
    reply, events = await chat.send(
        "food for me", {"intent": "order", "has_food_signal": False, **said}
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


async def test_the_usual_from_another_restaurant_asks_before_emptying_the_cart(new_chat):
    chat, usual = await new_chat(), dish(max_price=300)
    other = dish(max_price=300, other_than=usual["restaurant_id"])
    await chat.buy(usual)
    await chat.order_food(other)
    reply, _ = await chat.send("my usual instead", USUAL)
    assert "Should I empty it" in reply and await chat.cart() == {other["id"]: 1}
    reply, _ = await chat.send("yes")
    assert "Reply yes" in reply and await chat.cart() == {usual["id"]: 1}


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


async def test_an_empty_search_gives_the_model_real_safe_dishes_to_suggest(new_chat):
    chat = await new_chat(allergens=["shellfish"])
    await chat.send("prawn curry, under 300", {"intent": "order", "dishes": ["prawn curry"]})
    result = json.loads(chat.model.results[0])
    assert result["restaurants"] == []
    offered = [d for r in result["available_instead"] for d in r["matching_dishes"]]
    assert offered
    assert all("shellfish" not in d["allergens"] and d["price"] <= 300 for d in offered)


async def test_a_suggestion_has_to_name_a_dish(new_chat):
    chat = await new_chat(allergens=["shellfish"])
    vague = chat.model.call("reply", text="No prawn curry. How about something else?")
    real = dish(without="shellfish")
    named = chat.model.call("reply", text=f"No prawn curry. How about {real['name']}?")
    look = chat.model.call("search_restaurants", query=real["name"])
    order = {"intent": "order", "dishes": ["prawn curry"]}
    reply, _ = await chat.send("prawn curry", order, [look, vague, named])
    assert "NO_DISH_NAMED" in chat.model.results[-1]
    assert reply == f"No prawn curry. How about {real['name']}?"

    # It isn't asked forever: a reply without a dish is better than none.
    reply, _ = await chat.send("prawn curry", order, [vague] * 9)
    assert reply == "No prawn curry. How about something else?"


async def test_says_so_when_nothing_at_all_is_within_the_limit(new_chat):
    chat = await new_chat()
    chat.model.prompts.clear()
    reply, events = await chat.send(
        "a dessert under 20", {"intent": "order", "cuisine": "Desserts", "max_total": 20}
    )
    assert reply.startswith("I couldn't find any dish within Rs 20 that suits your diet")
    assert not chat.model.prompts  # code can say this without asking the model
    assert events[-1]["awaiting_confirmation"] is False


async def test_the_suggested_alternative_is_close_to_what_was_asked(new_chat):
    chat = await new_chat(city="Chennai", allergens=["egg"])
    await chat.send("egg fried rice please", {"intent": "order", "dishes": ["egg fried rice"]})
    result = json.loads(chat.model.results[0])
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
        {"intent": "order", "dishes": [other["name"]]},
        [chat.model.call("add_to_cart", dish_id=other["id"], replace_cart=True)],
    )
    assert "Should I empty it" in reply
    assert [i["dish_id"] for i in (await chat.get("/api/cart"))["items"]] == [first["id"]]

    reply, _ = await chat.send("yes")
    assert "new cart" in reply and "Reply yes" in reply
    assert [i["dish_id"] for i in (await chat.get("/api/cart"))["items"]] == [other["id"]]
    assert await chat.orders() == []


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


@pytest.mark.parametrize("message", ["yes, and add a dessert", "yes, make it two"])
async def test_agreeing_to_a_new_cart_and_asking_for_more(new_chat, message):
    chat = await new_chat()
    first = dish()
    other = dish(other_than=first["restaurant_id"])
    dessert = next(
        d for d in DISHES if d["restaurant_id"] == other["restaurant_id"] and d["id"] != other["id"]
    )
    await chat.order_food(first)
    await chat.order_food(other)  # "Should I empty it and add ... instead?"
    if "two" in message:
        reply, _ = await chat.send(
            message, {"intent": "set_quantity", "quantity": 2, "agrees": True}
        )
        expected = {other["id"]: 2}
    else:
        reply, _ = await chat.send(
            message,
            {"intent": "order", "dishes": [other["name"], "dessert"], "agrees": True},
            [chat.model.call("add_to_cart", dish_id=dessert["id"], say="And a dessert.")],
        )
        expected = {other["id"]: 1, dessert["id"]: 1}
    assert "new cart" in reply and "Reply yes" in reply
    items = (await chat.get("/api/cart"))["items"]
    assert {i["dish_id"]: i["quantity"] for i in items} == expected
    assert await chat.orders() == []


async def test_agreeing_to_a_new_cart_does_not_get_past_a_new_allergy(new_chat):
    chat = await new_chat()
    first = dish(without="dairy")
    other = dish(other_than=first["restaurant_id"], allergen="dairy")
    await chat.order_food(first)
    await chat.order_food(other)
    reply, events = await chat.send(
        "yes, but I'm allergic to dairy", {"intent": "order", "agrees": True}
    )
    assert tool_calls(events, "add_to_cart", "error")[0]["summary"].startswith("ALLERGEN_BLOCKED")
    assert "contains dairy" in reply
    assert [i["dish_id"] for i in (await chat.get("/api/cart"))["items"]] == [first["id"]]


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
