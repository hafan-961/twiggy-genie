import json

import pytest

from app.core.likeness import kind_of, spelled_right
from app.core.rules import dish_kind
from evals.judge import DISHES

NAMES = {dish_kind(dish["name"]) for dish in DISHES.values()}


@pytest.mark.parametrize(
    "typed, meant",
    [
        *[(typed, "rasmalai") for typed in ("rasamalai", "rasa malai", "Rasmalaai", "rasmale")],
        *[("gulab jamoon", "gulab jamun"), ("buttur chiken", "butter chicken")],
        *[("biriyani", "biryani"), ("masal dosa", "masala dosa"), ("vada pao", "vada pav")],
        # Another dish, or one of ours as it is
        *[(name, None) for name in ("jalebi", "pizza", "fish curry", "chicken 65", "coke", "")],
        *[(name, None) for name in ("biryani", "paneer tikka", "mutton korma", "kheer")],
    ],
)
def test_reads_other_spellings(typed, meant):
    assert spelled_right(typed, NAMES) == meant


def test_the_names_themselves_stay_as_they_are():
    changed = {
        name: found for name in NAMES if (found := spelled_right(name, NAMES)) != name.lower()
    }
    assert changed == {}, json.dumps(changed)


@pytest.mark.parametrize(
    "dish, cuisine",
    [
        *[(dish, "Desserts") for dish in ("jalebi", "ice cream", "kulfis", "chocolate cake")],
        *[
            ("fish curry", "Seafood"),
            ("cold coffee", "Desserts"),
            ("momos", "Chinese"),
            ("burger", "Street Food"),
        ],
        *[("chocolate shawarma", "Street Food"), ("something", None), ("", None)],
    ],
)
def test_knows_what_kind_of_food_a_dish_is(dish, cuisine):
    assert kind_of(dish) == cuisine


@pytest.mark.parametrize(
    "typed, meant",
    [
        ("panner tikka salad", "paneer tikka salad"),
        ("idly", "idli"),
        ("daal makhani", "dal makhani"),
    ],
)
def test_knows_the_usual_other_spellings(typed, meant):
    assert spelled_right(typed, NAMES) == meant
