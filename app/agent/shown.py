"""The dishes Genie showed to choose from, and which of them a message means.

An offer is {"options": [...]}: each option has its `items` and what we know about the dish. After
a question about them it stays open, with `about` for the one they asked about and `request` for
what they had asked for when we showed them.
"""

import re

from app.agent.asking import asks_about_these, asks_to_look
from app.agent.llm import Request
from app.agent.tools import as_text
from app.agent.wording import (
    asks_for_everything,
    asks_for_something_else,
    choices,
    goes_on,
    numbers_said,
    picks_by,
    takes_from,
    takes_it,
)
from app.core import rules

# Kept with each dish, for "the cheapest one" and "is the second one spicy?"
FACTS = ("price", "eta_minutes", "rating", "veg_type", "spice_level", "jain_friendly", "allergens")


def as_line(item: dict, quantity: int) -> dict:
    """What we keep of a line of the cart."""
    keys = ("dish_id", "name", "restaurant_id", "restaurant_name", "price")
    return {key: item[key] for key in keys} | {"quantity": quantity}


def as_item(dish: dict, quantity: int) -> dict:
    """A dish of a menu, the way the cart has it."""
    return as_line(dish | {"dish_id": dish["id"]}, quantity)


def option(dish: dict, quantity: int) -> dict:
    facts = {key: dish[key] for key in FACTS}
    over = dish.get("over_limit", False)
    return {"items": [as_item(dish, quantity)], "over_limit": over, **facts}


def are_the_same(options: list[dict], others: list[dict]) -> bool:
    """Whether two lists have the same dishes, in whatever order."""
    first, second = (
        {item["dish_id"] for o in each for item in o["items"]} for each in (options, others)
    )
    return first == second


def facts(options: list[dict]) -> str:
    """What the model gets to answer a question about them. By number, as in the list."""
    known = {}
    for number, each in enumerate(options, 1):
        dishes = [
            f"{i['quantity']} x {i['name']} from {i['restaurant_name']}" for i in each["items"]
        ]
        # Earlier orders, and chats from before 26 December 2026, have fewer of these.
        about = {key: each[key] for key in FACTS if key in each}
        known[number] = {"dish": " and ".join(dishes), **about}
    return as_text(known)


def picked(message: str, options: list[dict]) -> dict | None:
    """What a short answer takes: "2", "1 and 3", "the cheapest one", "the one from Grill Co 43".
    Also "add it to my cart", if it's one dish, or the same one from several places."""
    if by := picks_by(message):
        known = [each for each in options if by in each]
        best = max if by == "rating" else min
        return best(known, key=lambda each: each[by]) if known else None
    taken = [options[number] for number in choices(message, len(options))]
    if not taken:
        from_there = [
            each
            for each in options
            if all(takes_from(message, item["restaurant_name"]) for item in each["items"])
        ]
        taken = from_there if len(from_there) == 1 else []
    kinds = {rules.dish_kind(item["name"]) for each in options for item in each["items"]}
    if not taken and takes_it(message) and len(kinds) == 1:
        taken = options[:1]
        if len(options) > 1:
            place = taken[0]["items"][0]["restaurant_name"]
            return {**taken[0], "note": f"I took the first one, from {place}."}
    return together(taken)


def together(taken: list[dict]) -> dict | None:
    if len(taken) < 2:
        return next(iter(taken), None)
    return {
        "items": [item for each in taken for item in each["items"]],
        "over_limit": any(each.get("over_limit") for each in taken),
    }


def _spoken_of(text: str, options: list[dict]) -> list[dict]:
    """The ones that a question or an answer names, by number, restaurant or dish."""
    if numbers := numbers_said(text, len(options)):
        return [options[number] for number in numbers]

    def has(name: str) -> bool:
        return bool(re.search(rf"(?<!\w){re.escape(name.lower())}(?!\w)", text.lower()))

    found = [o for o in options if any(has(item["restaurant_name"]) for item in o["items"])]
    for shorten in (rules.dish_kind, str):  # "Butter Chicken", or even "Butter Chicken (Large)"
        named = [
            each
            for each in found or options
            if any(has(shorten(item["name"])) for item in each["items"])
        ]
        found = named or found
    return found


def talked_about(question: str, answer: str, offer: dict) -> dict | None:
    """Which one "add it" means after this. If neither names one, it's still the one of before:
    "how spicy is the second one?" "And does it have nuts?"."""
    options = offer["options"]
    named = _spoken_of(question, options) or _spoken_of(answer, options)
    if not named:
        return offer.get("about")
    return named[0] if len(named) == 1 else None


def is_asked_about(request: Request, message: str, offer: dict | None, last: dict) -> bool:
    """ "Is the second one spicy?", "which one do you recommend?": the answer is about the dishes we
    showed, so it isn't a new list. `last` is what they had asked for."""
    if not offer or request.agrees or request.intent not in ("other", "menu"):
        return False
    if asks_for_something_else(message):
        return False
    options = offer["options"]
    if request.intent == "menu":
        asks = "?" in message or asks_to_look(message)
        these = asks_about_these(message) or numbers_said(message, len(options))
        if not (asks and these) or asks_for_everything(message):
            return False
    items = [item for each in options for item in each["items"]]
    names = " ".join(f"{item['name']} {item['restaurant_name']}" for item in items).lower()
    named = [name.lower() for name in (*request.dishes, request.restaurant) if name]
    return all(name in names for name in named) and request.cuisine in (None, last.get("cuisine"))


def is_narrowed(request: Request, message: str, offer: dict | None) -> bool:
    """ "Cheaper ones?", "which of them are under 200?": the same dishes again, but fewer."""
    if not offer:
        return False
    if goes_on(message):  # but "is the second one cheaper than the first?" is a question
        return not numbers_said(message, len(offer["options"]))
    limits = (request.max_total, request.max_eta_minutes, request.diet, request.new_allergens)
    return asks_about_these(message) and (any(limits) or bool(rules.mentioned_allergens(message)))
