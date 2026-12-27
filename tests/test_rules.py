"""Safety rules. These need no database."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.core import rules
from app.core.allergens import allergen_names
from app.core.errors import AppError
from app.db.seed import DATA_DIR

TAGS = ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"]
DATASET = json.loads((DATA_DIR / "dishes.json").read_text(encoding="utf-8"))


def dish(name="Test Dish", veg_type="veg", jain_friendly=True, allergens=()):
    return SimpleNamespace(
        name=name, veg_type=veg_type, jain_friendly=jain_friendly, allergens=list(allergens)
    )


def restaurant(city="Pune", is_open=True, open_hours="10:00-23:00"):
    return SimpleNamespace(name="Test Kitchen", city=city, is_open=is_open, open_hours=open_hours)


def diner(diet="nonveg", allergens=(), city="Pune"):
    return rules.Diner(diet, rules.parse_allergens(allergens), city, 0.0, 0.0)


def at(clock: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-22T{clock}:00+05:30")


@pytest.mark.parametrize(
    ("diet", "veg_type", "jain_friendly", "allowed"),
    [
        ("veg", "veg", False, True),
        ("veg", "egg", False, False),
        ("veg", "nonveg", False, False),
        ("jain", "veg", True, True),
        ("jain", "veg", False, False),
        ("jain", "egg", True, False),
        ("eggetarian", "egg", False, True),
        ("eggetarian", "nonveg", False, False),
        ("nonveg", "nonveg", False, True),
        ("something else", "veg", True, False),
    ],
)
def test_diet(diet, veg_type, jain_friendly, allowed):
    assert rules.diet_allows(diet, veg_type, jain_friendly) is allowed


def test_diet_names():
    assert rules.normalize_diet("Vegetarian") == "veg"
    assert rules.normalize_diet("non-veg") == "nonveg"
    with pytest.raises(AppError):
        rules.normalize_diet("keto")


@pytest.mark.parametrize("tag", TAGS)
def test_each_allergen_blocks_only_dishes_with_it(tag):
    person = diner(allergens=[tag])
    error = rules.food_block_reason(person, dish(allergens=[tag]))
    assert error.code == "ALLERGEN_BLOCKED"
    others = [t for t in TAGS if t != tag]
    assert rules.food_block_reason(person, dish(allergens=others)) is None


@pytest.mark.parametrize("diet", rules.DIETS)
@pytest.mark.parametrize("tag", [None, *TAGS])
def test_whole_dataset_against_every_diet_and_allergen(diet, tag):
    person = diner(diet, [tag] if tag else [])
    for row in DATASET:
        unsafe = tag in row["allergens"] or not rules.diet_allows(
            diet, row["veg_type"], row["jain_friendly"]
        )
        assert (rules.food_block_reason(person, SimpleNamespace(**row)) is not None) == unsafe


@pytest.mark.parametrize(
    ("said", "tags"),
    [
        ("Peanuts", {"peanut"}),
        ("groundnut", {"peanut"}),
        ("milk", {"dairy"}),
        ("lactose", {"dairy"}),
        ("wheat", {"gluten"}),
        ("soya", {"soy"}),
        ("eggs", {"egg"}),
        ("prawns", {"shellfish"}),
        ("nuts", {"peanut", "tree_nut"}),
        ("tree nuts", {"tree_nut"}),
        ("cashews", {"tree_nut"}),
        ("peanut oil", {"peanut"}),
        ("shell fish", {"shellfish"}),
        ("Shell-Fish", {"shellfish"}),
        ("shell_fish", {"shellfish"}),
        ("treenuts", {"tree_nut"}),
        ("Tree-nuts", {"tree_nut"}),
        ("soybeans", {"soy"}),
        ("soy beans", {"soy"}),
        ("ground nuts", {"peanut"}),
        ("cheese", {"dairy"}),
        ("cheddar cheese", {"dairy"}),
        ("peanut butter", {"peanut"}),
        ("soy milk", {"soy"}),
        ("lobsters", {"shellfish"}),
        ("peanut allergy", {"peanut"}),
        ("I'm allergic to eggs", {"egg"}),
        ("nut-free", {"peanut", "tree_nut"}),
        ("ＳＯＹ", {"soy"}),
        # Several in one text
        ("peanut, dairy", {"peanut", "dairy"}),
        ("peanut dairy", {"peanut", "dairy"}),
        ("egg/soy;gluten", {"egg", "soy", "gluten"}),
        ("milk and prawns or wheat", {"dairy", "shellfish", "gluten"}),
        ("मूंगफली और दूध", {"peanut", "dairy"}),
        # As food laws call them
        ("Crustacean shellfish", {"shellfish"}),
        ("Molluscs", {"shellfish"}),
        ("Cereals containing gluten", {"gluten"}),
        ("Milk & milk products", {"dairy"}),
        ("Tree nuts (almond, cashew)", {"tree_nut"}),
        # Nothing else gets blocked by these
        ("eggplant", set()),
        ("coconut", set()),
        ("butternut squash", set()),
        ("nutmeg", set()),
        ("paneer", set()),
        ("butter chicken", set()),
        ("no known allergies", set()),
        ("N/A", set()),
    ],
)
def test_everyday_words_map_to_tags(said, tags):
    assert rules.parse_allergens([said]).tags == tags


@pytest.mark.parametrize(
    "said",
    ["shell fish", "treenuts", "soy beans", "cheese", "peanut, dairy", "Crustacean shellfish"],
)
def test_no_warning_about_what_the_labels_do_say(said):
    assert not rules.parse_allergens([said]).warnings


@pytest.mark.parametrize(
    ("said", "tag"),
    [("penuts", "peanut"), ("shelfish", "shellfish"), ("diary", "dairy"), ("glutin", "gluten")],
)
def test_a_typing_mistake_blocks_and_still_warns(said, tag):
    allergens = rules.parse_allergens([said])
    assert allergens.tags == {tag} and allergens.unverified == (said,)


def test_no_other_food_is_taken_for_a_typing_mistake():
    others = "avocado celery chicken mustard mushroom garlic pineapple salmon sesame lentil yeast"
    for food in others.split():
        assert not rules.parse_allergens([food]).tags, food


def test_part_of_a_list_that_we_do_not_know_is_still_flagged():
    allergens = rules.parse_allergens(["sesame seeds, peanut", "🥜"])
    assert allergens.tags == {"peanut"} and allergens.unverified == ("sesame", "🥜")


def test_allergies_are_kept_by_the_name_on_the_label():
    said = ["Shell Fish", "peanut, dairy", "peanuts", "sesame", "none"]
    kept = allergen_names(said)
    assert kept == ["shellfish", "dairy", "peanut", "sesame"]
    assert allergen_names(kept) == kept


def test_fish_is_matched_by_name_and_flagged_as_unverified():
    person = diner(allergens=["fish"])
    assert rules.food_block_reason(person, dish("Fish Fry", "nonveg")).code == "ALLERGEN_BLOCKED"
    assert person.allergens.warnings


def test_seafood_covers_shellfish_and_fish():
    person = diner(allergens=["seafood"])
    assert rules.food_block_reason(person, dish("Fish Fry", "nonveg"))
    assert rules.food_block_reason(person, dish("Crab Masala", "nonveg", False, ["shellfish"]))


def test_unknown_allergen_warns_instead_of_claiming_safety():
    allergens = rules.parse_allergens(["sesame", "none", " "])
    assert allergens.unverified == ("sesame",)
    assert "sesame" in allergens.warnings[0]
    assert rules.food_block_reason(diner(allergens=["sesame"]), dish("Sesame Toast"))


@pytest.mark.parametrize(
    ("hours", "clock", "is_within"),
    [
        ("10:00-23:00", "09:59", False),
        ("10:00-23:00", "10:00", True),
        ("10:00-23:00", "23:00", False),
        ("18:00-02:00", "01:30", True),
        ("18:00-02:00", "23:30", True),
        ("18:00-02:00", "12:00", False),
    ],
)
def test_opening_hours(hours, clock, is_within):
    assert rules.within_hours(hours, at(clock)) is is_within


def test_closed_flag_always_blocks_and_hours_only_when_enforced():
    closed = restaurant(is_open=False)
    assert rules.block_reason(diner(), closed, dish()).code == "RESTAURANT_CLOSED"
    night = at("03:00")
    assert rules.block_reason(diner(), restaurant(), dish(), now=night) is None
    error = rules.block_reason(diner(), restaurant(), dish(), enforce_hours=True, now=night)
    assert error.code == "RESTAURANT_CLOSED" and "is closed until 10 am." in error.message
    # One that is switched off doesn't open at 10 either.
    error = rules.block_reason(diner(), closed, dish(), enforce_hours=True, now=night)
    assert "is closed right now." in error.message


@pytest.mark.parametrize(
    ("time", "said"),
    [("10:00", "10 am"), ("18:30", "6:30 pm"), ("00:00", "12 am"), ("12:00", "12 pm")],
)
def test_says_a_time_as_people_do(time, said):
    assert rules.clock(at(time)) == said
    assert rules.clock(at(time).astimezone(UTC)) == said  # wherever the server is


def test_other_city_is_blocked():
    error = rules.block_reason(diner(city="Delhi"), restaurant(city="Pune"), dish())
    assert error.code == "OTHER_CITY"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("no peanuts please", ["peanut"]),
        ("a dinner without dairy under 350", ["dairy"]),
        ("jain food, gluten free", ["gluten"]),
        ("I am allergic to soy", ["soy"]),
        ("I have a tree nut allergy", ["tree_nut"]),
        ("no cashews or prawns", ["cashew", "prawn"]),
        ("no shell fish or soy beans please", ["shellfish", "soybean"]),
        ("something without butter chicken or bread", []),
        ("no problem, nut-free and lactose intolerant", ["lactose", "nut"]),
        ("no onions, no rush. peanut chikki please", []),
        ("mujhe moongfali aur doodh se allergy hai", ["doodh", "moongfali"]),
        ("mujhe allergy hai peanuts se", ["peanut"]),
        ("bina anda ke kuch do", ["anda"]),
        ("kaju mat dalna, machli nahi khata", ["kaju", "machli"]),
        ("मुझे मूंगफली से एलर्जी है", ["मूंगफली"]),
        ("ek anda curry do, jaldi mat karo", []),
    ],
)
def test_allergies_stated_in_a_message(text, expected):
    assert rules.mentioned_allergens(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("something spicy under 300", 300),
        ("below Rs. 1,500", 1500),
        ("within ₹250", 250),
        ("arrives within 30 minutes", None),
        ("under 300 minutes", None),
        ("kuch teekha 300 ke andar", 300),
        ("250 rupaye tak kuch bhi", 250),
        ("300 रुपये से कम", 300),
        ("30 minute ke andar", None),
        ("order 10 biryanis", None),
    ],
)
def test_price_limit_stated_in_a_message(text, expected):
    assert rules.stated_limit(text) == expected


@pytest.mark.parametrize(
    "text, expected",
    [
        ("find me some non veg prefference", True),
        ("Non-Veg menu", True),
        ("nonvegetarian food under 300, no peanuts", True),
        ("kuch non veg khila do", True),
        ("no, non veg", True),  # correcting us
        ("something with meat", True),
        ("मुझे नॉनवेज चाहिए", True),
        # Turned around, or both. The model decides what these mean.
        ("no non veg please", False),
        ("I don't eat non-veg", False),
        ("anything but non veg", False),
        ("non veg nahi chahiye", False),
        ("नॉन वेज मत दिखाओ", False),
        ("veg and non veg both", False),
        # Not about it at all.
        ("veg momos", False),
        ("chicken biryani", False),
        ("a meatball", False),
        ("non-vegan is fine", False),
    ],
)
def test_non_veg_asked_for_in_plain_words(text, expected):
    assert rules.wants_nonveg(text) is expected


PRICE, TIME = "max_total", "max_eta_minutes"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("no limit", {PRICE, TIME}),
        ("No  limits please", {PRICE, TIME}),
        ("forget the limit", {PRICE, TIME}),
        ("any price is ok", {PRICE}),
        ("price doesn’t matter", {PRICE}),
        ("money is not an issue, get me a dosa", {PRICE}),
        ("remove my price limit", {PRICE}),
        ("koi bhi price chalega", {PRICE}),
        ("कोई लिमिट नहीं", {PRICE, TIME}),
        ("no time limit", {TIME}),
        ("no rush", {TIME}),
        # Anything less clear leaves the limit alone.
        ("what's the price?", set()),
        ("price does matter", set()),
        ("no, limit it to 300", set()),
        ("i have no time", set()),
        ("remove the dosa", set()),
        ("any", set()),
        ("something under 300", set()),
    ],
)
def test_only_plain_words_lift_a_limit(text, expected):
    assert rules.limits_taken_back(text) == expected


@pytest.mark.parametrize(
    "hours, clock, changes",
    [
        ("10:00-23:00", "09:00", "10:00"),
        ("10:00-23:00", "22:30", "23:00"),
        ("18:00-02:00", "23:30", "02:00"),
        ("18:00-02:00", "12:00", "18:00"),
    ],
)
def test_next_change_is_the_next_opening_or_closing(hours, clock, changes):
    change = rules.next_change(hours, at(clock))
    assert change > at(clock) and change.strftime("%H:%M") == changes


@pytest.mark.parametrize(
    "before, total, asked, budget, refused",
    [
        (400, 600, None, 500, True),
        (400, 500, None, 500, False),
        (400, 600, 1_000, 500, True),  # "under Rs 1000" doesn't raise the budget
        (400, 600, 1_000_000, 500, False),  # they chose to have no limit
        (100, 400, 300, 500, True),
        (100, 400, 300, None, True),
        (900, 600, None, 500, False),  # taking out is always fine
        (0, 9_000, None, None, False),
    ],
)
def test_order_limit(before, total, asked, budget, refused):
    if not refused:
        rules.check_order_limit(before, total, asked, budget)
        return
    with pytest.raises(AppError) as error:
        rules.check_order_limit(before, total, asked, budget)
    assert error.value.code == "LIMIT_EXCEEDED"


@pytest.mark.parametrize(
    "text, vegan",
    [
        ("vegan food please", True),
        ("I don't eat meat I'm vegan", True),
        ("no, vegan", True),
        ("nothing non-vegan", True),
        ("hi dont need vegan food", False),
        ("I don’t want any vegan food", False),
        ("I'm not a vegan", False),
        ("vegan nahi chahiye", False),
        ("non-vegan is fine", False),
    ],
)
def test_vegan_only_if_they_want_it(text, vegan):
    assert rules.wants_vegan(text) is vegan
    assert rules.mentioned_allergens(text) == (["dairy", "egg"] if vegan else [])


@pytest.mark.parametrize(
    "text, refused",
    [
        ("avoid non veg", True),
        ("avoid non veg food", True),
        ("no meat please", True),
        ("anything but non veg", True),
        ("non veg nahi chahiye", True),
        ("नॉन वेज मत दिखाओ", True),
        ("no, non veg", False),
        ("nothing but non veg", False),
        ("don't you have non veg", False),
        ("is there no non veg?", False),
        ("non veg nahi hai", False),  # "there is none"
        ("dont show me veg only non veg", False),
        ("I don't want veg food", False),
    ],
)
def test_refuses_non_veg_in_plain_words(text, refused):
    assert rules.refuses_nonveg(text) is refused


def test_no_veg_food_means_non_veg():
    assert rules.wants_nonveg("I don't want veg food")
    assert not rules.wants_nonveg("no veg biryani")
