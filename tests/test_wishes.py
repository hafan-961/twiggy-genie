"""The login page shows six wishes, each with the dish it brings (frontend/src/start/wishes.json).
They are written there by hand, so this checks them against the dataset."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
DATA = ROOT / "data/twiggy_genie_v1"
WISHES = json.loads((ROOT / "frontend/src/start/wishes.json").read_text())

# What each wish asks for. The price limit is read from the sentence itself.
PROMISES = {
    "Something creamy and mild, vegetarian, under ₹250.": lambda dish, _: (
        dish["veg_type"] == "veg" and dish["spice_level"] <= 1 and "dairy" in dish["allergens"]
    ),
    "Chinese for dinner, no meat, under ₹200.": lambda dish, restaurant: (
        restaurant["cuisine"] == "Chinese" and dish["veg_type"] != "nonveg"
    ),
    "A light lunch, nothing spicy, ready in ten minutes.": lambda dish, restaurant: (
        restaurant["cuisine"] == "Healthy"
        and dish["spice_level"] == 0
        and dish["prep_minutes"] <= 10
    ),
    "Jain food, gluten free.": lambda dish, _: (
        dish["jain_friendly"] and "gluten" not in dish["allergens"]
    ),
    "Dessert. Chocolate. Under ₹200.": lambda dish, restaurant: (
        restaurant["cuisine"] == "Desserts" and "Chocolate" in dish["name"]
    ),
    "Egg fried rice, please.": lambda dish, _: dish["name"] == "Egg Fried Rice",
}


@pytest.mark.parametrize("wish", WISHES, ids=lambda wish: wish["picture"])
def test_the_dish_exists_and_fits_the_wish(wish):
    restaurants = {
        each["id"]: each
        for each in json.loads((DATA / "restaurants.json").read_text())
        if (each["name"], each["city"]) == (wish["restaurant"], wish["city"]) and each["is_open"]
    }
    assert restaurants, "no such restaurant in that city, or it is closed"
    dishes = [
        dish
        for dish in json.loads((DATA / "dishes.json").read_text())
        if dish["restaurant_id"] in restaurants
        and (dish["name"], dish["price"]) == (wish["dish"], wish["price"])
    ]
    assert dishes, "they don't sell it at that price"

    said = wish["say"].replace("\u00a0", " ")  # it keeps "under" and the price on one line
    fits = PROMISES[said]  # a new wish needs a promise here
    # A restaurant can list one dish twice, at the same price.
    assert any(fits(dish, restaurants[dish["restaurant_id"]]) for dish in dishes)
    if "₹" in said:
        assert wish["price"] < int(said.split("₹")[1].rstrip("."))


@pytest.mark.parametrize("wish", WISHES, ids=lambda wish: wish["picture"])
def test_it_has_a_picture(wish):
    assert (ROOT / f"frontend/public/wishes/{wish['picture']}.webp").stat().st_size > 0
