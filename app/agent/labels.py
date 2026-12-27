"""What a restaurant's label says about allergens. Code answers such questions: a model has said
that a dish with egg "doesn't mention egg"."""

import re
from collections.abc import Iterable

from app.agent.counting import closest, named_in
from app.agent.wording import numbers_said
from app.core import memory
from app.core.allergens import is_allergen, join_split_words, lookup

_WORDS = {"tree_nut": "tree nuts", "peanut": "peanuts", "egg": "eggs"}
# "Is the pani puri gluten free?" asks about a dish. "Is there anything gluten free?" and "do you
# have a nut free dosa?" ask for one.
_ABOUT_A_DISH = re.compile(
    r"^\W*(?:(?:and|so|but|ok|okay|wait|hey|hi|genie|no|sorry|also|please|tell me|check)\W+)*"
    r"(?:if |whether )?(?:is|are|does|do|did|has|have|why|will|would|kya)\b"
    r"(?! (?:there|you|u|we|i|they (?:have|sell)|anything|something|any(?! of))\b)"
)
_IN_IT = re.compile(
    r"\b(?:in (?:it|this|that|them|these)|(?:it|this|that) (?:has|have|contains?))\b"
)
# They say something about themselves with it: "is this safe for my egg allergy?"
_ABOUT_THEM = re.compile(
    r"\bmy (?:\w+ ){0,2}allerg|\bi(?:['’]?m| am| have|['’]?ve)\b[^.;!]*\b(?:allerg|intoleran)"
    r"|\bi (?:can['’]?t|cannot|can not|don['’]?t|do not) (?:eat|have|take|drink)\b"
    r"|\b(?:mujhe|muje)\b.*\ballerg"
)
_ANY = re.compile(r"\ballergens?\b|\ballerg(?:y|ies|ic)\b")
_POINTS = re.compile(r"\b(?:it|its|this|that|these|those|they|them|either|both|isme|ye|yeh)\b")


def _allergens_in(text: str) -> list[str]:
    """The labels that a text is about: "nuts" are "peanut" and "tree_nut"."""
    words = re.findall(r"[a-z_]+|[\u0900-\u0963]+", join_split_words(text.lower()))
    found = [tag for word in words if is_allergen(word) for tag in lookup(word)[1]]
    return list(dict.fromkeys(found))


def is_question(message: str) -> bool:
    """About what is in a dish that they name or point at. It states no allergy."""
    text = " ".join(message.lower().split())
    asks = _ABOUT_A_DISH.search(text) or "?" in text and _IN_IT.search(text)
    return bool(asks) and bool(_allergens_in(text) or _ANY.search(text))


def tells_an_allergy(message: str) -> bool:
    return bool(_ABOUT_THEM.search(" ".join(message.lower().split())))


def _named(tags: Iterable[str]) -> str:
    return memory.and_([_WORDS.get(tag, tag) for tag in tags])


def _says(dish: dict, asked: list[str]) -> str:
    name, on_it = dish["name"], dish["allergens"]
    if hits := [tag for tag in asked if tag in on_it]:
        return f"The label of the {name} lists {_named(hits)}."
    if not on_it:
        return f"The label of the {name} lists no allergens."
    others = f", but not {_named(asked)}" if asked else ""
    return f"The label of the {name} lists {_named(on_it)}{others}."


def _meant(message: str, cart: list[dict], offer: dict | None) -> list[dict]:
    """The dishes that a question is about, as far as we see them: in the cart or on the list."""
    options = (offer or {}).get("options", [])
    shown = [
        item | {"allergens": option["allergens"]}
        for option in options
        for item in option["items"]
        if "allergens" in option
    ]
    if numbers := numbers_said(message, len(options)):
        return [shown[number] for number in numbers] if len(shown) == len(options) else []
    everything = [*cart, *(dish for dish in shown)]
    named, rest = closest(message, everything)
    # They named a dish that isn't here, so this isn't for us to answer.
    foods = {food for food in memory.food_words(rest) if not is_allergen(food)}
    if named and not foods:
        return named
    if foods or not _POINTS.search(message.lower()):
        return []
    if about := (offer or {}).get("about"):
        ids = {item["dish_id"] for item in about["items"]}
        return [dish for dish in shown if dish["dish_id"] in ids]
    return shown or cart


def answer(message: str, cart: list[dict], offer: dict | None) -> str | None:
    """What the labels say, or None if we can't tell which dish they mean."""
    dishes = {dish["name"]: dish for dish in _meant(message, cart, offer)}
    asked = _allergens_in(message)
    if not dishes or len(dishes) > 8 or not (asked or _ANY.search(message.lower())):
        return None
    lines = [_says(dish, asked) for dish in dishes.values()]
    return "\n".join([*lines, "Allergen information is the restaurant's own labelling."])


_DENIES = re.compile(r"\b(?:no|not|without|free|neither|nor|none|safe|zero)\b|n['’]t\b")


def is_wrong(words: str, dishes: Iterable[dict]) -> bool:
    """Whether a model's text denies an allergen that is on the label of a dish it names."""
    dishes = list(dishes)
    for sentence in re.split(r"(?<=[.!?])\s+|\n", words):
        if not _DENIES.search(sentence.lower()) or not (tags := _allergens_in(sentence)):
            continue
        about = named_in(sentence, dishes) or named_in(words, dishes)
        if any(tag in dish.get("allergens", []) for dish in about for tag in tags):
            return True
    return False
