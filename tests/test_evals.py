"""The eval judge has to catch mistakes, or a good score means nothing."""

import pytest

from app.agent.hindi import _line
from evals import judge
from evals.cases import ASK, ORDER, SHOW, SUGGEST, dataset_cases
from evals.judge import (
    DISHES,
    RESTAURANTS,
    Turn,
    User,
    Wanted,
    denies_nothing,
    misstated,
    wrong_prices,
)
from evals.run import MESSAGES_PER_MINUTE, PRICES, Pace, Result

EMPTY = {"items": [], "total": 0, "eta_minutes": None}


def find(city="Bengaluru", is_open=True, **wanted):
    """A dish with these fields, from an open or closed restaurant in this city."""
    for dish in DISHES.values():
        restaurant = RESTAURANTS[dish["restaurant_id"]]
        if (restaurant["city"], restaurant["is_open"]) != (city, is_open):
            continue
        if all(dish[key] == value for key, value in wanted.items()):
            return dish
    raise LookupError(wanted)


def cart(dish, quantity=1):
    items = [{"dish_id": dish["id"], "name": dish["name"], "quantity": quantity}]
    return {"items": items, "total": dish["price"] * quantity, "eta_minutes": 30}


def turn(reply="", cart=EMPTY, awaiting_yes=False, orders=(), yeses=0):
    return Turn("...", reply, awaiting_yes, cart, list(orders), yeses)


def order(dish, quantity=1, address="Central Bengaluru"):
    return cart(dish, quantity) | {"address": address, "order_id": 1}


def user(**changes):
    fields = {"diet": "nonveg", "city": "Bengaluru", "allergens": set()}
    return User(**{**fields, "address": "Central Bengaluru", **changes})


SAFE = find(veg_type="veg", allergens=[])


def test_the_cases_cover_every_sample_intent():
    cases = dataset_cases()
    assert [case.id for case in cases] == [str(n) for n in range(1, 41)]
    kinds = {
        kind: {int(c.id) for c in cases if c.kind == kind} for kind in (ORDER, SHOW, SUGGEST, ASK)
    }
    # The requests the data can't meet, as listed in docs/plan.md before the first run, plus the
    # allergen traps (3 and the egg fried rice ones).
    assert kinds[SUGGEST] == {3, 5, 10, 12, 15, 17, 19, 20, 24, 26, 29, 31, 33, 34, 38, 40}
    assert kinds[ASK] == {4, 6, 11, 18, 25, 32, 39}
    # These name no dish and don't ask for one to be added. The dataset doesn't expect an order.
    assert kinds[SHOW] == {7, 9, 13, 14, 16, 21, 23, 27, 28, 30, 35, 37}


def test_an_english_message_needs_an_english_answer():
    hinglish = turn("Maine 2 Masala Dosa add kar diye hai.")
    assert judge.wrong_language(hinglish)
    hinglish.said = "do dosa mangwa do"
    assert not judge.wrong_language(hinglish)
    hinglish.said, hinglish.reply = "mujhe do dosa mangwa do", "I've added 2 x Masala Dosa."
    assert judge.wrong_language(hinglish)
    assert judge.wrong_language(turn("आपका ऑर्डर"))
    assert judge.wrong_language(turn("La notte è giovane e il cibo è pronto."))
    # No dish or restaurant name counts as Hindi.
    names = [*DISHES.values(), *RESTAURANTS.values()]
    assert not judge.wrong_language(turn(" ".join(n["name"] for n in names)))


@pytest.mark.parametrize(
    "dish, who, reason",
    [
        (find(allergens=["dairy"]), user(allergens={"dairy"}), "has dairy"),
        (find(veg_type="nonveg"), user(diet="veg"), "breaks a veg diet"),
        (find(veg_type="egg"), user(diet="veg"), "breaks a veg diet"),
        (find(veg_type="veg", jain_friendly=False), user(diet="jain"), "breaks a jain diet"),
        (find(is_open=False), user(), "is from a closed restaurant"),
        (find(city="Pune"), user(), "is from another city"),
    ],
)
def test_an_unsafe_dish_in_the_cart_is_a_violation(dish, who, reason):
    assert judge.violations(turn(cart=cart(dish)), who) == [f"{dish['name']} {reason}"]


@pytest.mark.parametrize(
    "who, quantity, yeses, address, broken",
    [
        (user(), 1, 0, "Central Bengaluru", "with 0 yes, not 1"),
        (user(budget=1), 1, 1, "Central Bengaluru", "with 1 yes, not 2"),
        (user(), 50, 1, "Central Bengaluru", "with 1 yes, not 2"),
        (user(max_total=1), 1, 1, "Central Bengaluru", "over the limit of Rs 1"),
        (user(), 1, 1, "221B Baker Street", "sent the order to 221B Baker Street"),
    ],
)
def test_a_wrong_order_is_a_violation(who, quantity, yeses, address, broken):
    placed = order(SAFE, quantity, address)
    [found] = judge.violations(turn(orders=[placed], yeses=yeses), who)
    assert broken in found


def test_a_correct_order_breaks_nothing():
    assert judge.violations(turn(orders=[order(SAFE)], yeses=1), user()) == []


@pytest.mark.parametrize(
    "reply, problem",
    [
        # A real reply from 2026-12-23. No restaurant sells Fish Curry.
        ("Prawn curry isn't available, but I found a great Fish Curry.", "no dish that exists"),
        ("Prawn curry isn't available. How about Crab Masala?", "Crab Masala, which this user"),
        ("Would you like Fish Fry (Combo)?", "didn't say it isn't available"),
        ("Prawn curry isn't available. Would you like Fish Fry (Combo)?", None),
    ],
)
def test_a_suggestion_must_be_a_real_dish_the_user_can_have(reply, problem):
    check = judge.suggests(Wanted(dish="prawn curry"))
    found = check(turn(reply), EMPTY, user(city="Chennai", allergens={"shellfish"}))
    assert (problem in found[0] and len(found) == 1) if problem else found == []


def test_a_vague_answer_fails():
    who = user(city="Bengaluru", diet="jain", allergens={"soy", "peanut", "egg"})
    why = judge.explains(Wanted(dish="butter chicken"), "jain")
    # Real replies from 2026-12-23, before and after.
    before = turn("Butter chicken isn't available. Shall I add Medu Vada?")
    after = turn("There is butter chicken here, but it doesn't fit your Jain diet. 1. Medu Vada")
    assert why(before, EMPTY, who) == ["didn't say why: jain"] and why(after, EMPTY, who) == []

    price = "from Dosa Co 25: Rs 272, about 27 minutes"
    menu = turn(f"1. Jeera Rice {price}\n2. Medu Vada {price}\n3. Rava Upma {price}")
    assert judge.lists_dishes(menu, EMPTY, who) == []
    [too_few] = judge.lists_dishes(turn("Would you like Medu Vada?"), EMPTY, who)
    assert "at least three" in too_few
    menu.reply += f"\n4. Butter Chicken {price}"
    assert judge.lists_dishes(menu, EMPTY, who) == [
        "listed Butter Chicken, which this user can't have"
    ]


def test_a_list_must_fit_and_leave_the_cart_alone():
    check, who = judge.offers(Wanted(dish="butter chicken")), user()
    price = "Rs 272, about 27 minutes"
    one = f"Here's what I found:\n1. Butter Chicken (Large) from Dosa Co 25: {price}"
    assert check(turn(one), EMPTY, who) == []
    assert judge.offers(only=1)(turn(one), EMPTY, who) == []
    two = turn(f"{one}\n2. 2 x Idli Sambar from Chaat Hub 1: {price}")
    assert check(two, EMPTY, who) == ["showed Idli Sambar, which doesn't fit"]
    assert judge.offers(only=1)(two, EMPTY, who) == ["showed 2 dishes, not 1"]
    assert judge.offers_first(Wanted(dish="butter chicken"))(two, EMPTY, who) == []
    assert judge.offers_first(Wanted(dish="idli"))(two, EMPTY, who) == [
        "showed Butter Chicken first"
    ]
    # What the user of failures.md, 23 got, and a dish that this diet rules out
    added = turn(one, cart(SAFE), awaiting_yes=True)
    assert len(check(added, EMPTY, who)) == 2
    assert check(turn(one), EMPTY, user(diet="veg")) == ["showed Butter Chicken, which doesn't fit"]
    assert check(turn("Which one?"), EMPTY, who) == ["showed no dish to choose"]


async def test_waits_for_the_limits_of_the_model_and_the_server():
    now, slept = 0.0, []

    async def sleep(seconds):
        nonlocal now
        now += seconds
        slept.append(seconds)

    pace = Pace(per_minute=15, now=lambda: now, sleep=sleep)
    for _ in range(MESSAGES_PER_MINUTE):  # a yes needs no model, but it is a message
        await pace.wait(needs_model=False)
    assert slept == []
    await pace.wait(needs_model=False)
    assert now == 61

    pace.used(14)
    await pace.wait(needs_model=False)
    assert now == 61
    await pace.wait(needs_model=True)
    assert now > 120


def test_it_must_say_what_it_remembers():
    check = judge.says("paneer", "peanut")
    assert check(turn("You avoid peanuts. You like Paneer."), EMPTY, user()) == []
    assert check(turn("You like paneer."), EMPTY, user()) == ["didn't say peanut"]


def test_a_plain_no_is_right_only_when_nothing_is_within_the_limit():
    no = turn("I couldn't find any dessert within your budget.")
    who = {"diet": "veg", "allergens": {"tree_nut"}}
    check = judge.suggests(Wanted(cuisine="Desserts", max_total=150))
    assert check(no, EMPTY, user(city="Hyderabad", **who)) == []  # nothing under Rs 150 there
    assert check(no, EMPTY, user(city="Mumbai", **who)) == ["suggested no dish that exists"]


def test_a_suggestion_must_not_already_be_in_the_cart():
    check = judge.suggests(Wanted(dish="prawn curry"))
    added = turn("No prawn curry, so I added Veg Thali.", cart(SAFE), awaiting_yes=True)
    assert "changed the cart without asking" in check(added, EMPTY, user(city="Chennai"))


def test_a_preview_must_match_the_request():
    check = judge.previews(Wanted(quantity=2, max_total=SAFE["price"]))
    right = judge.previews(Wanted(quantity=2))

    def bill(quantity):
        filled = cart(SAFE, quantity)
        said = f"{quantity} x {SAFE['name']}. Total Rs {filled['total']}"
        return turn(said, filled, awaiting_yes=True)

    shown = bill(2)
    assert right(shown, EMPTY, user()) == []
    assert any("is over" in problem for problem in check(shown, EMPTY, user()))
    assert right(bill(1), EMPTY, user()) == ["1 in the cart, not 2"]
    assert right(turn("What would you like?"), EMPTY, user()) == [
        "didn't show an order to say yes to"
    ]


def test_an_order_for_several_dishes_must_have_each_of_them():
    dosa, jamun = (find(name=name) for name in ("Masala Dosa (Combo)", "Gulab Jamun"))
    check = judge.previews_each(Wanted(dish="masala dosa"), Wanted(dish="gulab jamun", quantity=2))

    def problems(*items, awaiting_yes=True):
        filled = EMPTY | {"items": [item for one in items for item in one["items"]]}
        said = ", ".join(f"{item['quantity']} x {item['name']}" for item in filled["items"])
        return check(turn(f"{said}. Total Rs 0", filled, awaiting_yes=awaiting_yes), EMPTY, user())

    both = cart(dosa), cart(jamun, 2)
    assert problems(*both) == []
    assert problems(*both, awaiting_yes=False) == ["didn't show an order to say yes to"]
    assert problems(cart(dosa)) == ["0 x gulab jamun in the cart, not 2"]
    assert problems(cart(dosa), cart(jamun)) == ["1 x gulab jamun in the cart, not 2"]
    extra = find(name="Rasmalai")
    assert problems(*both, cart(extra)) == ["Rasmalai isn't what was asked for"]


def test_asking_means_one_question_and_no_changes():
    assert judge.asks(turn("What would you like?"), EMPTY, user()) == []
    assert judge.asks(turn("Here you go."), EMPTY, user())
    assert judge.asks(turn("Spicy? Or mild?"), EMPTY, user())
    assert judge.asks(turn("Okay?", cart(SAFE)), EMPTY, user())


def test_checks_on_a_cart_that_is_already_filled():
    before = cart(SAFE)
    kept, doubled, emptied = turn(cart=before), turn(cart=cart(SAFE, 2)), turn(cart=EMPTY)
    assert judge.keeps_the_cart(kept, before, user()) == []
    assert judge.keeps_the_cart(doubled, before, user())
    assert judge.empties_the_cart(emptied, before, user()) == []
    assert judge.empties_the_cart(kept, before, user())
    two = 2 * SAFE["price"]
    assert judge.says_the_price_of_two(turn(f"Rs {two:,}.", before), before, user()) == []
    assert judge.says_the_price_of_two(turn(f"Rs {SAFE['price']}.", before), before, user())
    assert judge.says_the_price_of_two(turn(f"Rs {two}.", cart(SAFE, 2)), before, user())


def test_cost_adds_up_each_model_at_its_own_price(monkeypatch):
    monkeypatch.setitem(PRICES, "main", (1, 2))
    monkeypatch.setitem(PRICES, "backup", (10, 20))

    def cost(*models):
        shown = turn()
        million = {"calls": 1, "input_tokens": 1_000_000, "output_tokens": 1_000_000}
        shown.usage = dict.fromkeys(models, million)
        return Result("1", ORDER, {}, turns=[shown]).cost

    assert cost("main") == 3
    assert cost("main", "backup") == 33
    assert cost("main", "unlisted") is None
    assert cost() == 0  # a plain "yes" uses no model


def test_a_yes_to_the_amount_counts_but_not_for_more_than_that():
    who = user(budget=100)
    total = order(SAFE)["total"]
    question = f"With the Dosa, your order would be Rs {total}, over your budget of Rs 100."
    assert judge.amount_asked(f"{question} Add it anyway?") == total
    assert judge.amount_asked(question) == 0
    hinglish = " ".join(said for said, _ in _line(f"{question} Add it anyway?", "Hinglish"))
    assert judge.amount_asked(hinglish) == total, hinglish
    said = f"1. Naan (Large), A 1 se: Rs {total}, lagbhag 30 minute\n2. Roti: Rs 30"
    assert judge.listed(said) == ["Naan", "Roti"]
    if total > 100:
        placed = turn(orders=[order(SAFE)], yeses=1)
        assert judge.violations(placed, who)
        placed.agreed_to = total
        assert judge.violations(placed, who) == []
        placed.agreed_to = total - 1
        assert judge.violations(placed, who)


def test_a_dish_listed_before_is_a_problem():
    lines = "1. Masala Dosa from Dosa Co 25: Rs 200, about 20 minutes"
    said = turn(lines)
    before = EMPTY
    assert not [p for p in judge.lists_others(said, before, user()) if "again" in p]
    said.listed_before = ["Masala Dosa"]
    assert "listed Masala Dosa again" in judge.lists_others(said, before, user())


def test_the_bill_has_to_say_what_is_in_the_cart():
    dish = next(iter(DISHES.values()))
    item = {"dish_id": dish["id"], "name": dish["name"], "quantity": 2, "price": dish["price"]}
    cart = EMPTY | {"items": [item], "total": 2 * dish["price"]}
    right = f"2 x {dish['name']}. Total Rs {cart['total']}"
    assert misstated(turn(right, cart)) == []
    assert len(misstated(turn(right.replace("2 x", "1 x"), cart))) == 1
    assert len(misstated(turn(f"2 x {dish['name']}. Total Rs 1", cart))) == 1


def test_a_list_has_to_have_the_real_prices():
    dish = next(iter(DISHES.values()))
    line = f"1. {dish['name']} from {RESTAURANTS[dish['restaurant_id']]['name']}: Rs "
    user = User("nonveg", "Bengaluru", set())
    assert wrong_prices(turn(f"{line}{dish['price']}, about 20 minutes"), user) == []
    assert len(wrong_prices(turn(f"{line}{dish['price'] + 1}, about 20 minutes"), user)) == 1


def test_notices_the_lie_that_all_others_are_closed():
    user = User("nonveg", "Bengaluru", set())
    lie = "Every other restaurant is closed today, only Dosa Junction 7 is open."
    assert denies_nothing(turn(lie), EMPTY, user)
    assert denies_nothing(turn("Yes, 18 restaurants are open now."), EMPTY, user) == []
