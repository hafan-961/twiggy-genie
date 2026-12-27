"""What people say in a chat that Genie used to misread: more than one restaurant, "menu",
a yes with a number, changes to several dishes, and questions about a label."""

import pytest
from langchain_core.messages import AIMessage

from app.agent import claims, labels, places, remembering
from app.agent.counting import changes, only_count
from app.agent.hindi import language_to_use
from app.agent.wording import is_done_choosing, is_yes, sets_a_diet, wants_menu, without_what
from tests.test_genie import BY_ID, DISHES, RESTAURANTS, dish, dish_lists, listed, tool_calls
from tests.test_genie import genie_server as genie_server
from tests.test_genie import new_chat as new_chat

BUTTER_CHICKEN = {"intent": "order", "dishes": ["butter chicken"]}


async def names(chat):
    """What is in the cart: {(dish, restaurant): how many}."""
    items = (await chat.get("/api/cart"))["items"]
    return {(i["name"].split(" (")[0], i["restaurant_name"]): i["quantity"] for i in items}


async def no_model(chat, monkeypatch, message):
    """Send something that code has to understand by itself."""

    async def asked(*_):
        raise AssertionError(f"the model was asked about {message!r}")

    with monkeypatch.context() as patch:
        patch.setattr(chat.model, "understand", asked)
        return await chat.send(message)


async def with_a_bill(new_chat, *dishes, **profile):
    chat = await new_chat(**profile)
    for each in dishes:
        await chat.order_food(each)
    return chat


def two_dishes():
    first = dish(max_price=300, veg_type="veg")
    kind = first["name"].split(" (")[0]
    second = next(
        d
        for d in DISHES
        if d["restaurant_id"] == first["restaurant_id"]
        and not set(d["name"].split(" (")[0].split()) & set(kind.split())
    )
    return first, second


# --- one dish from two restaurants ---


@pytest.mark.parametrize("listed_first", [False, True])
@pytest.mark.parametrize("restaurant", [None, "Dosa Co"])  # models read one of them at most
async def test_a_dish_from_two_restaurants_is_two_dishes(new_chat, listed_first, restaurant):
    chat = await new_chat()
    if listed_first:
        await chat.send("show me butter chicken", BUTTER_CHICKEN | {"intent": "menu"})
    ask = BUTTER_CHICKEN | {"dishes": ["butter chicken", "chaat"], "restaurant": restaurant}
    reply, events = await chat.send("add butter chicken from dosa co and chaat house", ask)
    both = {("Butter Chicken", "Dosa Co 25"): 1, ("Butter Chicken", "Chaat House 49"): 1}
    assert await names(chat) == both
    assert "From Dosa Co 25: 1 x" in reply and "From Chaat House 49: 1 x" in reply
    assert events[-1]["awaiting_confirmation"] is True


async def test_each_dish_from_its_own_restaurant(new_chat):
    chat = await new_chat()
    ask = {"intent": "order", "dishes": ["butter chicken", "jeera rice"]}
    message = "2 butter chicken from dosa co 25 and a jeera rice from chat house"
    await chat.send(message, ask)
    assert await names(chat) == {
        ("Butter Chicken", "Dosa Co 25"): 2,
        ("Jeera Rice", "Chaat House 49"): 1,
    }


async def test_says_so_if_one_of_two_restaurants_does_not_have_it(new_chat):
    chat = await new_chat()
    message = "add butter chicken from dosa co and dragon hub"
    reply, _ = await chat.send(message, BUTTER_CHICKEN)
    assert "There's no butter chicken at Dragon Hub 67 that suits you." in reply
    assert await names(chat) == {("Butter Chicken", "Dosa Co 25"): 1}


async def test_two_restaurants_do_not_get_past_an_allergy(new_chat):
    chat = await new_chat(allergens=["dairy"])
    await chat.send("add butter chicken from dosa co and chaat house", BUTTER_CHICKEN)
    assert await names(chat) == {}


async def test_showing_a_dish_of_two_restaurants_adds_nothing(new_chat):
    chat = await new_chat()
    ask = BUTTER_CHICKEN | {"intent": "menu"}
    _, events = await chat.send("show me butter chicken from dosa co and chaat house", ask)
    [shown] = dish_lists(events)
    assert {d["restaurant_name"] for d in shown["dishes"]} == {"Dosa Co 25", "Chaat House 49"}
    assert await names(chat) == {}


def test_finds_the_restaurants_in_a_message():
    here = [r["name"] for r in RESTAURANTS.values() if r["city"] == "Bengaluru"]

    def found(message):
        return [spot.names for spot in places.spots(message, here)]

    assert found("from dosa co and chat house") == [("Dosa Co 25",), ("Chaat House 49",)]
    assert found("from dosa junction") == [("Dosa Junction 7", "Dosa Junction 97")]
    assert found("from Dosa Junction 97") == [("Dosa Junction 97",)]
    assert found("from Dosa Co 99") == [] and found("two dosas and a chaat") == []


# --- the menu ---


async def test_menu_is_the_same_menu_whatever_came_before(new_chat, monkeypatch):
    chat = await new_chat()
    fresh, _ = await no_model(chat, monkeypatch, "menu")
    assert fresh.startswith("Here's the menu:") and len(listed(fresh)) == 8
    assert "There is more on the menu" in fresh and "cuisine: Chinese, Desserts, " in fresh
    await chat.send("show me butter chicken", BUTTER_CHICKEN | {"intent": "menu"})
    again, _ = await no_model(chat, monkeypatch, "what's on the menu?")
    assert listed(again) == listed(fresh)
    # But right after it, there is no use in the same one.
    more, _ = await no_model(chat, monkeypatch, "menu")
    assert more.startswith("More dishes") and not set(listed(more)) & set(listed(fresh))


async def test_the_menu_of_a_restaurant_without_its_number(new_chat):
    chat = await new_chat()
    reply, _ = await chat.send("menu of dosa co", {"intent": "menu", "restaurant": "dosa co"})
    assert reply.startswith("Dosa Co 25 has:")
    # Two are called that, so it asks which.
    ask = {"intent": "menu", "restaurant": "dosa junction"}
    reply, _ = await chat.send("menu of dosa junction", ask)
    assert reply == "Which one: Dosa Junction 97 or Dosa Junction 7?"
    reply, _ = await chat.send("Dosa Junction 97")
    assert reply.startswith("Dosa Junction 97 has:")


@pytest.mark.parametrize(
    "message",
    ["menu", "menu please", "give me menu list", "menu dikhao", "open the menu", "send me menu"],
)
def test_recognises_a_wish_for_the_menu(message):
    assert wants_menu(message)


def test_the_menu_of_something_is_for_the_model():
    assert not wants_menu("menu of dosa co") and not wants_menu("dessert menu")


# --- yes, no and how many ---

YES = """yes, go ahead and place the order|haan bhai order kar do|haan bhai|Ha Karlo.|jee haan ji
|yes looks good|yes I confirm|yes that's right|of course|definitely|yesss|go for it|haan kardo
|theek hai kar do|जी|हाँ कर दीजिए|order kar do|yes let's do it"""
NOT_YES = """2 kar do|do kar do|haan do kar do|order 2|yes, 2 please|yes, two please|2 कर दो
|दो कर दो|yes 2|confirm 3|order now?|haan?|you sure?|yes, but make it two|cancel kar do|ok
|yes and a coke|yes not now|add kar do|don't order"""


@pytest.mark.parametrize("message", [m.strip() for m in YES.split("|") if "jee" not in m])
def test_recognises_a_yes(message):
    assert is_yes(message)


@pytest.mark.parametrize("message", [m.strip() for m in NOT_YES.split("|")])
def test_a_yes_with_anything_else_is_no_yes(message):
    assert not is_yes(message)


@pytest.mark.parametrize(
    "message, count",
    [
        *[(text, 2) for text in ("2 kar do", "yes, 2 please", "order 2", "no, 2", "दो कर दो")],
        *[(text, 2) for text in ("one more", "one more please", "ek aur", "another one")],
        *[(text, 3) for text in ("2 more please", "make it three", "haan teen kar do")],
    ],
)
async def test_a_number_changes_the_order_and_places_nothing(new_chat, monkeypatch, message, count):
    d = dish(max_price=300)
    chat = await with_a_bill(new_chat, d)
    reply, events = await no_model(chat, monkeypatch, message)
    assert await chat.cart() == {d["id"]: count} and await chat.orders() == []
    assert events[-1]["awaiting_confirmation"] is True
    assert str(d["price"] * count) in reply


async def test_one_more_of_several_dishes_asks_which(new_chat, monkeypatch):
    first, second = two_dishes()
    chat = await with_a_bill(new_chat, first, second)
    reply, _ = await no_model(chat, monkeypatch, "one more please")
    assert reply == f"Which one: {first['name']} or {second['name']}?"
    await no_model(chat, monkeypatch, f"the {second['name'].split(' (')[0]}")
    assert await chat.cart() == {first["id"]: 1, second["id"]: 2}
    await no_model(chat, monkeypatch, "make both three")
    assert await chat.cart() == {first["id"]: 3, second["id"]: 3}


@pytest.mark.parametrize("message", ["nothing else", "no, that's all", "bas itna hi", "no more"])
async def test_nothing_else_shows_the_bill(new_chat, monkeypatch, message):
    chat = await with_a_bill(new_chat, dish(max_price=300))
    reply, events = await no_model(chat, monkeypatch, message)
    assert events[-1]["awaiting_confirmation"] is True and not dish_lists(events)
    assert await chat.orders() == [] and not listed(reply)


def test_what_is_not_the_end_of_choosing():
    for text in ("no more onions", "nothing spicy", "show more", "is that all?", "it is good"):
        assert not is_done_choosing(text), text


async def test_asking_whether_to_order_orders_nothing(new_chat, monkeypatch):
    chat = await with_a_bill(new_chat, dish(max_price=300))
    reply, _ = await no_model(chat, monkeypatch, "order now?")
    assert reply.startswith("Shall I place the order for Rs") and await chat.orders() == []
    await no_model(chat, monkeypatch, "👍")
    assert len(await chat.orders()) == 1


async def test_a_thumbs_up_is_only_an_ok(new_chat, monkeypatch):
    chat = await with_a_bill(new_chat, dish(max_price=300))
    reply, _ = await no_model(chat, monkeypatch, "👍")
    assert reply.startswith("Shall I place the order") and await chat.orders() == []


# --- several changes at once ---


async def test_two_changes_in_one_message(new_chat, monkeypatch):
    first, second = two_dishes()
    chat = await with_a_bill(new_chat, first, second)
    kinds = [d["name"].split(" (")[0].lower() for d in (first, second)]
    reply, _ = await no_model(
        chat, monkeypatch, f"make the {kinds[0]} three and drop the {kinds[1]}"
    )
    assert await chat.cart() == {first["id"]: 3}
    assert f"I've removed the {second['name']}. It's 3 x {first['name']} now." in reply


async def test_yes_and_make_it_more_orders_only_after_another_yes(new_chat, monkeypatch):
    first, second = two_dishes()
    chat = await with_a_bill(new_chat, first, second)
    kind = first["name"].split(" (")[0].lower()
    await no_model(chat, monkeypatch, f"yes, and make the {kind} two and place the order")
    assert await chat.cart() == {first["id"]: 2, second["id"]: 1} and await chat.orders() == []


async def test_a_change_the_model_forgets_is_made_all_the_same(new_chat):
    """It said "updated to 3", and the bill had one."""
    first, second = two_dishes()
    chat = await with_a_bill(new_chat, first, second)
    kind = first["name"].split(" (")[0].lower()
    third = dish(max_price=200, other_than=first["restaurant_id"])
    add = chat.model.call("add_to_cart", dish_id=third["id"], say=f"Set the {kind} to 3.")
    ask = {"intent": "edit", "dishes": [third["name"]]}
    message = f"make the {kind} three and add a {third['name'].split(' (')[0]}"
    reply, _ = await chat.send(message, ask, [add])
    assert (await chat.cart())[first["id"]] == 3 and third["id"] in await chat.cart()
    assert f"3 x {first['name']}" in reply


async def test_swapping_a_dish_that_is_not_there_asks(new_chat):
    d = next(d for d in DISHES if "Dosa" in d["name"] and RESTAURANTS[d["restaurant_id"]]["is_open"]
             and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru")  # fmt: skip
    chat = await with_a_bill(new_chat, d)
    other = dish(max_price=300, other_than=d["restaurant_id"])
    swap = chat.model.call("add_to_cart", dish_id=other["id"], replace_dish_id=d["id"], say="Ok.")
    ask = {"intent": "edit", "refers_to": "paneer"}
    reply, _ = await chat.send("swap the paneer for something milder", ask, [swap])
    assert reply.startswith(f"There's no paneer in your cart, only the {d['name']}.")
    assert await chat.cart() == {d["id"]: 1}


async def test_the_usual_without_one_of_its_dishes(new_chat):
    first, second = two_dishes()
    chat = await with_a_bill(new_chat, first, second)
    await chat.send("yes")
    kind = second["name"].split(" (")[0].lower()
    ask = {"intent": "order", "repeat": "usual", "dishes": [kind]}
    await chat.send(f"my usual but without the {kind}", ask)
    assert await chat.cart() == {first["id"]: 1}
    assert without_what("the usual without the rice").strip() == "the rice"


# --- veg dishes next to a meat dish ---


@pytest.mark.parametrize(
    "message",
    ["what veg dishes do you have?", "also show me veg desserts", "a veg dish for my wife"],
)
async def test_asking_for_veg_dishes_keeps_the_chicken(new_chat, message):
    meat = dish(veg_type="nonveg", max_price=300)
    chat = await with_a_bill(new_chat, meat)
    reply, events = await chat.send(message, {"intent": "menu", "diet": "veg"})
    assert "I removed" not in reply and await chat.cart() == {meat["id"]: 1}
    [shown] = dish_lists(events)
    assert {d["veg_type"] for d in shown["dishes"]} == {"veg"}


async def test_saying_they_are_vegetarian_still_takes_it_out(new_chat):
    meat = dish(veg_type="nonveg", max_price=300)
    for message in ("I'm vegetarian", "make it all veg"):
        chat = await with_a_bill(new_chat, meat)
        reply, _ = await chat.send(message, {"intent": "edit", "diet": "veg"})
        assert "it isn't vegetarian" in reply and await chat.cart() == {}
    assert sets_a_diet("only veg food please") and not sets_a_diet("a veg starter")


# --- labels ---


async def test_a_question_about_a_label_is_answered_from_it(new_chat, monkeypatch):
    d = dish(allergen="gluten", without="egg", max_price=300)
    chat = await with_a_bill(new_chat, d)
    reply, _ = await no_model(chat, monkeypatch, "is it gluten free?")
    assert reply.startswith(f"The label of the {d['name']} lists gluten.")
    reply, _ = await no_model(chat, monkeypatch, "does this have egg?")
    assert "but not eggs." in reply
    # It was only a question, so nothing is hidden or taken out.
    cart = await chat.get("/api/cart")
    assert cart["limits"]["allergens"] == [] and await chat.cart() == {d["id"]: 1}


async def test_is_it_safe_for_my_allergy_does_both(new_chat):
    bad, fine = dish(allergen="egg"), dish(without="egg", max_price=300)
    chat = await with_a_bill(new_chat, bad, fine)
    reply, _ = await chat.send("is this safe for my egg allergy?", {"new_allergens": ["egg"]})
    assert f"I removed {bad['name']}: it has egg." in reply
    assert f"The label of the {bad['name']}" not in reply
    assert await chat.cart() == {fine["id"]: 1}
    assert (await chat.get("/api/cart"))["limits"]["allergens"] == ["egg"]


async def test_the_model_cannot_deny_what_is_on_the_label(new_chat):
    d = dish(allergen="peanut", max_price=300)
    chat = await with_a_bill(new_chat, d)
    wrong = chat.model.call("reply", text=f"The {d['name']} has no peanuts, enjoy!")
    right = chat.model.call("reply", text="It does have peanuts.")
    reply, _ = await chat.send("tell me about it", {"intent": "other"}, [wrong, right])
    assert "no peanuts" not in reply and "It does have peanuts." in reply


def test_a_wish_is_no_question_about_a_label():
    for text in ("do you have a gluten free dosa?", "anything nut free?", "no peanuts please"):
        assert not labels.is_question(text), text
    assert labels.is_question("is the pani puri gluten free?")


# --- what the model says ---


async def test_code_never_reaches_the_user(new_chat):
    d = dish(max_price=300)
    chat = await new_chat()
    raw = AIMessage(f'{{"dish_id": "{d["id"]}", "mode": "set", "quantity": 1, "say": "Here."}}')
    reply, _ = await chat.send(
        f"get me {d['name']}", {"intent": "order", "dishes": [d["name"]]}, [raw]
    )
    assert "{" not in reply and "dish_id" not in reply
    assert await chat.cart() == {d["id"]: 1}


async def test_words_that_do_not_go_with_the_cart_are_replaced(new_chat):
    d, other = dish(max_price=300), BY_ID["D0615"]
    chat = await new_chat()
    look = chat.model.call("get_menu", restaurant_id=other["restaurant_id"])
    add = chat.model.call("add_to_cart", dish_id=d["id"], say="Added the Butter Chicken (Large).")
    ask = {"intent": "order", "dishes": [d["name"]]}
    reply, _ = await chat.send(f"get me {d['name']}", ask, [look, add])
    assert "Butter Chicken" not in reply and f"I've added the {d['name']}." in reply


async def test_the_model_cannot_say_that_it_ordered(new_chat):
    d = dish(max_price=300)
    chat = await new_chat()
    add = chat.model.call("add_to_cart", dish_id=d["id"], say="Your order has been placed!")
    ask = {"intent": "order", "dishes": [d["name"]]}
    reply, _ = await chat.send(f"get me {d['name']}", ask, [add])
    assert "has been placed" not in reply and "Reply yes" in reply and await chat.orders() == []
    assert not claims.says_it_ordered("Shall I place the order?")


# --- undoing ---


async def test_a_vague_cancel_names_the_order_and_asks(new_chat):
    chat = await with_a_bill(new_chat, dish(max_price=300))
    await chat.send("yes")
    [order] = await chat.orders()
    reply, events = await chat.send("cancel it", {"intent": "cancel"})
    assert reply == f"Shall I cancel order #{order['order_id']}, Rs {order['total']}?"
    assert not tool_calls(events, "cancel_order") and events[-1]["yes_or_no"] is True
    reply, _ = await chat.send("yes")
    assert "CANCELLED" in reply


async def test_the_model_alone_cannot_empty_the_cart(new_chat):
    d = dish(max_price=300)
    chat = await with_a_bill(new_chat, d)
    reply, _ = await chat.send("hmm, I'm not sure about this", {"intent": "empty_cart"})
    assert reply == "Shall I take everything out of your cart?"
    assert await chat.cart() == {d["id"]: 1}


async def test_two_plates_of_a_dish_are_not_counted_twice(new_chat):
    d = dish(max_price=100)
    chat = await with_a_bill(new_chat, d)
    limit = d["price"] * 2 + 10
    await chat.send(f"my limit is {limit}", {"intent": "other", "max_total": limit})
    add = chat.model.call("add_to_cart", dish_id=d["id"], quantity=2, mode="set", say="Two it is.")
    ask = {"intent": "order", "dishes": [d["name"]], "quantity": 2}
    await chat.send(f"I'd like that {d['name']}, a couple of them", ask, [add])
    assert await chat.cart() == {d["id"]: 2}


# --- words only ---


def test_reads_changes_part_by_part():
    cart = [
        {"dish_id": "A", "name": "Kadai Paneer (Large)", "quantity": 1},
        {"dish_id": "B", "name": "Chicken Kathi Roll", "quantity": 2},
    ]

    def read(message):
        found = changes(message, cart)
        return found.counts, found.whole

    assert read("add one more roll") == ({"B": 3}, True)
    assert read("paneer hata do") == ({"A": 0}, True)
    assert read("make the paneer three and drop the dessert") == ({"A": 3}, False)
    for text in (
        "swap the paneer for a dosa",
        "is the roll spicy?",
        "add 2 rolls",
        "I love paneer",
    ):
        assert read(text) == ({}, False), text
    assert only_count("the first one") is None and only_count("show more") is None


def test_a_hurried_hello_is_no_hinglish():
    assert language_to_use("hu", []) == "English"
    assert language_to_use("hu", ["मेन्यू दिखाओ"]) == "Hindi"


# --- the rest of the report ---


async def test_the_address_does_not_go_to_the_model(new_chat):
    chat = await new_chat()
    d = dish(max_price=300)
    reply, _ = await chat.order_food(d)
    address = (await chat.get("/api/cart"))["limits"]["address"]
    assert f"to {address}." in reply
    await chat.send("is that a good choice?")
    assert address not in chat.model.conversation and "Total Rs" in chat.model.conversation
    assert address not in str(chat.model.prompts[-1])


async def test_points_a_vegetarian_who_eats_eggs_to_the_profile(new_chat):
    chat = await new_chat(diet="veg")
    reply, _ = await chat.send("I'm vegetarian but I eat eggs", {"intent": "other"})
    assert "choose Eggetarian in your profile" in reply
    chat = await new_chat(diet="eggetarian")
    reply, _ = await chat.send("I'm vegetarian but I eat eggs", {"intent": "other"})
    assert "Eggetarian" not in reply and "remember" not in reply


# --- from playing with the real models ---


async def test_changes_the_one_of_a_restaurant(new_chat, monkeypatch):
    chat = await new_chat()
    reply, _ = await chat.send("add butter chicken from dosa co and chaat house")
    assert "from Dosa Co 25 and the Butter Chicken (Large) from Chaat House 49." in reply
    dosa, chaat = ("Butter Chicken", "Dosa Co 25"), ("Butter Chicken", "Chaat House 49")
    await no_model(chat, monkeypatch, "make the dosa co one 2")
    assert await names(chat) == {dosa: 2, chaat: 1}
    await no_model(chat, monkeypatch, "remove the one from chaat house")
    assert await names(chat) == {dosa: 2}


async def test_asking_for_the_total_shows_the_bill_after_anything(new_chat, monkeypatch):
    chat = await with_a_bill(new_chat, dish(max_price=300))
    await chat.send("does it taste good?")
    reply, events = await no_model(chat, monkeypatch, "total?")
    assert "Total Rs" in reply and events[-1]["awaiting_confirmation"]


async def test_a_limit_the_model_made_up_does_not_count(new_chat):
    chat = await with_a_bill(new_chat, dish(max_price=300))
    total = (await chat.get("/api/cart"))["total"]
    await chat.send("hmm nice one", {"intent": "other", "max_total": total})
    assert "limit" not in (await chat.send("anything else?"))[0]


async def test_one_of_the_list_and_one_from_another_restaurant(new_chat):
    chat = await new_chat()
    reply, _ = await chat.send("menu of dosa co")
    ask = {"intent": "order", "dishes": ["jeera rice"], "restaurant": "chaat house"}
    await chat.send("add the first one and a jeera rice from chaat house", ask)
    has = await names(chat)
    assert has.pop(("Jeera Rice", "Chaat House 49")) == 1
    [((name, place), count)] = has.items()
    assert (place, count) == ("Dosa Co 25", 1) and f"1. {name}" in reply


async def test_which_one_is_the_cheapest(new_chat, monkeypatch):
    chat = await new_chat()
    reply, events = await chat.send("menu of dosa co")
    lowest = min(d["price"] for d in dish_lists(events)[0]["dishes"])
    reply, _ = await no_model(chat, monkeypatch, "which is the cheapest?")
    assert reply.startswith("The cheapest of those is the ") and f"for Rs {lowest}." in reply
    await no_model(chat, monkeypatch, "add it")
    assert (await chat.get("/api/cart"))["total"] == lowest


@pytest.mark.parametrize("message", ["ok order it", "no thanks, place the order"])
async def test_ordering_after_small_talk_shows_the_bill(new_chat, monkeypatch, message):
    chat = await with_a_bill(new_chat, dish(max_price=300))
    await chat.send("nice weather")
    reply, events = await no_model(chat, monkeypatch, message)
    assert "Total Rs" in reply and events[-1]["awaiting_confirmation"] and not await chat.orders()


async def test_a_second_dish_is_not_dropped_after_picking_one(new_chat):
    """The model said again what was added already, and nothing about the idli."""
    chat = await new_chat()
    await chat.send("menu of dosa co")
    ask = {"intent": "order", "dishes": ["idli"], "quantity": 2}
    again = chat.model.call("reply", text="Added the dish.")
    sorry = chat.model.call("reply", text="They have no idli there. Chaat Hub 1 does.")
    reply, _ = await chat.send("i'll take the cheapest one and 2 idli", ask, [again, sorry])
    assert "Added the dish." not in reply and "no idli" in reply


async def test_two_restaurants_with_one_name_are_not_mixed_up(new_chat):
    chat = await new_chat()
    for number in ("7", "97"):
        await chat.send("list all restaurants")
        reply, _ = await chat.send(f"menu of Dosa Junction {number}")
        assert reply.startswith(f"Dosa Junction {number} has:")
    await chat.send("list all restaurants")
    reply, _ = await chat.send("menu of dosa junction")
    assert reply.startswith("Which one: Dosa Junction 97 or Dosa Junction 7?")


# --- "avoid soy", "avoid non veg", "I don't need vegan food" ---


def shown_dishes(events):
    return [BY_ID[d["id"]] for each in dish_lists(events) for d in each["dishes"]]


async def test_a_user_who_does_not_need_vegan_food_and_avoids_non_veg(new_chat, monkeypatch):
    """Their own chat. It hid dairy and egg, looked for biryani, talked about the empty cart, and
    took "non veg" for an allergy."""
    chat = await new_chat()
    await chat.send("hi")
    reply, events = await no_model(chat, monkeypatch, "hi dont need vegan food")
    assert reply.startswith("Okay, it doesn't have to be vegan.")
    assert shown_dishes(events) and dish_lists(events)[0]["exclude_allergens"] == []

    reply, events = await no_model(chat, monkeypatch, "avoid soy food")
    assert reply.startswith("In this chat I'll leave out every dish with soy.")
    assert shown_dishes(events) and not any("soy" in d["allergens"] for d in shown_dishes(events))
    assert events[-1]["diet"] is None

    reply, events = await no_model(chat, monkeypatch, "avoid non veg")
    assert reply.startswith("In this chat I'll show you only vegetarian dishes.")
    assert "cart is empty" not in reply and events[-1]["diet"] == "veg"
    assert shown_dishes(events) and {d["veg_type"] for d in shown_dishes(events)} == {"veg"}
    assert dish_lists(events)[0]["exclude_allergens"] == ["soy"]
    _, events = await no_model(chat, monkeypatch, "show more")
    assert {d["veg_type"] for d in shown_dishes(events)} == {"veg"}


async def test_avoiding_non_veg_takes_it_out_of_the_cart(new_chat, monkeypatch):
    chat = await with_a_bill(new_chat, dish(max_price=300, veg_type="nonveg"))
    reply, _ = await no_model(chat, monkeypatch, "avoid non veg")
    assert "it isn't vegetarian" in reply and await names(chat) == {}


async def test_avoiding_non_veg_ends_the_search_for_chicken(new_chat, monkeypatch):
    chat = await new_chat()
    reply, _ = await no_model(chat, monkeypatch, "add a chicken biryani")
    assert "no chicken biryani" in reply
    reply, events = await no_model(chat, monkeypatch, "avoid non veg")
    assert "biryani" not in reply and {d["veg_type"] for d in shown_dishes(events)} == {"veg"}


async def test_a_diet_is_never_an_allergy(new_chat):
    """Whatever the model makes of it, in words that code can't read all of."""
    chat = await new_chat()
    said = {"intent": "menu", "new_allergens": ["non veg", "soy"]}
    _, events = await chat.send("my guests wouldn't touch any non veg, nor soy", said)
    assert dish_lists(events)[0]["exclude_allergens"] == ["soy"]
    assert {d["veg_type"] for d in shown_dishes(events)} == {"veg"}


async def test_vegan_still_leaves_out_dairy_and_egg(new_chat):
    chat = await new_chat()
    _, events = await chat.send("vegan food please", {"intent": "menu", "diet": "veg"})
    assert dish_lists(events)[0]["exclude_allergens"] == ["dairy", "egg"]
    assert {d["veg_type"] for d in shown_dishes(events)} == {"veg"}


@pytest.mark.parametrize(
    "message, only_that",
    [
        ("avoid soy food", True),
        ("no peanuts and no soy", True),
        ("hi, no non veg please", True),
        ("mujhe non veg nahi chahiye", True),
        ("i want soy food but no dairy", False),
        ("no nuts, show me a dosa", False),
        ("avoid vegan and show non veg", False),
        ("does it have no soy", False),
        ("i'm allergic to soy", False),  # that is about them, and goes into the profile
        ("vegan dinner please", False),
        ("no veg biryani", False),
    ],
)
def test_only_rules_something_out(message, only_that):
    assert remembering.only_rules_out(message) is only_that
