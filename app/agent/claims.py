"""Checks what a model says against the cart. Its sentence can name another dish than the one it
added, or a number that it never set, and the user reads that before the bill."""

import re

from app.agent.counting import named_in
from app.agent.places import without_number
from app.agent.wording import claims_a_change
from app.core import memory, rules

# "Your order is placed", "I've ordered it": only place_order can do that, and code says it.
_ORDERED = re.compile(
    r"\border(?:ed)?\b(?: #?\d+)?(?: (?:is|has|was|now|been|successfully|all))* "
    r"(?:placed|confirmed|on (?:its|the) way|complete[d]?|booked|being prepared)\b"
    r"|\b(?:i|we)(?:['’]ve| have)?(?: just| now)? (?:ordered|placed|confirmed)\b"
    r"|\b(?:placed|confirmed) (?:your|the|an) order\b"
    r"|\border (?:ho|kar|de|place) (?:gaya|diya|chuka)\b"
    r"|ऑर्डर (?:हो|कर|दे) (?:गया|दिया|चुका)",
    re.IGNORECASE,
)
# Raw code instead of words
_CODE = re.compile(
    r"[{}]|\bdish_id\b|\badd_to_cart\b|\bsearch_restaurants\b|\bget_menu\b|\bD\d{4}\b"
)
_COUNT = re.compile(
    r"\b(\d{1,2}) ?x\b|\b(?:to|quantity(?: of| to)?|now) (\d{1,2})\b(?! ?(?:min|rs|₹))"
)


def says_it_ordered(words: str) -> bool:
    return bool(_ORDERED.search(words))


def is_code(words: str) -> bool:
    return bool(_CODE.search(words))


def _lines(cart: dict) -> dict[str, dict]:
    return {line["dish_id"]: line for line in cart["items"]}


def is_wrong(words: str, before: dict, after: dict, known: list[dict]) -> bool:
    """Whether a sentence about a change doesn't go with the change. `known`: all dishes that the
    model has seen."""
    had, has = _lines(before), _lines(after)
    changed = [
        line
        for dish_id, line in {**had, **has}.items()
        if had.get(dish_id, {}).get("quantity") != has.get(dish_id, {}).get("quantity")
    ]
    ours = {rules.dish_kind(line["name"]) for line in [*had.values(), *has.values()]}
    counts = {line["quantity"] for line in has.values()}
    for sentence in re.split(r"(?<=[.!?])\s+|\n", words):
        if not claims_a_change(sentence):
            continue
        if not had and re.search(r"\b(?:already|more)\b", sentence.lower()):
            return True  # the cart was empty
        named = {rules.dish_kind(dish["name"]) for dish in named_in(sentence, known)}
        # "Paneer Butter Masala" also has the words of others, so one that fits will do.
        if named and not named & ours:
            return True
        said = [int(one or two) for one, two in _COUNT.findall(sentence)]
        if any(number not in counts for number in said if number):
            return True
        places = {
            dish["restaurant_name"]
            for dish in known
            if without_number(dish["restaurant_name"]).lower() in sentence.lower()
        }
        whose = {line["restaurant_name"] for line in changed}
        if places and (not places & whose or len(whose) > 1 and len(places) == 1):
            return True
    return False


def what_changed(before: dict, after: dict) -> str:
    """ "I've added the Dosa and 2 x Lassi.", going by what is in the cart now."""
    had, has = _lines(before), _lines(after)
    every = [line["name"] for line in {**had, **has}.values()]

    def name(line: dict) -> str:  # two called the same are told apart by their restaurant
        twice = every.count(line["name"]) > 1
        return f"{line['name']} from {line['restaurant_name']}" if twice else line["name"]

    new = [
        f"the {name(line)}" if line["quantity"] == 1 else f"{line['quantity']} x {name(line)}"
        for dish_id, line in has.items()
        if dish_id not in had
    ]
    gone = [f"the {name(line)}" for dish_id, line in had.items() if dish_id not in has]
    other = [
        f"{line['quantity']} x {name(line)}"
        for dish_id, line in has.items()
        if dish_id in had and had[dish_id]["quantity"] != line["quantity"]
    ]
    said = [f"I've added {memory.and_(new)}."] if new else []
    said += [f"I've removed {memory.and_(gone)}."] if gone else []
    said += [f"It's {memory.and_(other)} now."] if other else []
    return " ".join(said) or "That's already in your cart."
