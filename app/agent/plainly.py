"""Reads plain requests without a model: "add 2 butter chicken from dosa co", "menu of dosa co",
"something spicy under 300", "what's in my cart?".

The free models run out, are slow, and the weaker ones misread a sentence as plain as these. But
code only answers for a message of which it knows every word. All others go to the model.
"""

import re

from app.agent.llm import Request
from app.core import likeness, memory

_PLACE = r"(?:cafe|co|corner|darbar|express|hub|house|junction|kitchen|point)"
_NUMBERS = {
    **{"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6},
    **{"ek": 1, "teen": 3, "char": 4, "paanch": 5},
}

_CART = re.compile(
    r"(?:(?:can|could) you )?"
    r"(?:(?:show|see|view|check|open)(?: me)? |what(?: is|s)(?: there)? in )?"
    r"(?:my |the )?cart(?: now| please| dikhao)?"
    r"|what do i have in (?:my|the) cart|what(?: is|s) (?:there )?in (?:my|the) cart(?: now)?"
)
_TRACK = re.compile(
    r"(?:(?:can|could) you )?(?:please )?(?:track|where(?: is|s)) (?:my|the) (?:order|food)"
    r"(?: now| please)?"
    r"|(?:(?:what(?: is|s)|check|show(?: me)?|tell me) )?(?:the )?(?:status of my order"
    r"|(?:my )?order status)(?: please)?"
    r"|mera order kaha+n? (?:hai|pahu?ncha)"
)
_CANCEL = re.compile(r"(?:please )?cancel (?:my |the )?(?:last )?order(?: please)?")

# How a request starts, and how it ends
_HELLO = r"(?:(?:hi|hey|hello|ok|okay|please|pls|plz|genie|and|also|bhai|now) )*"
_CAN_YOU = r"(?:(?:can|could|will|would) (?:you|u|i|we) (?:please |pls |just |also )?)"
_FETCH = r"(?:add|order|get|give|buy|bring|send|have|put)"
_WANT = r"(?:i|we) (?:just |also |really )?(?:want|need|would like|d like|wanna|ll have|ll take)"
_ASKS = re.compile(
    rf"{_CAN_YOU}?{_FETCH}(?: me| us)?(?: also)?|{_WANT}(?: to (?:{_FETCH}|eat|try|buy))?"
    r"|(?:mujhe|muje|mereko)"
)
_LOOKS = re.compile(
    rf"{_CAN_YOU}?(?:(?:show|give|send|open|see|get)(?: me)? )?(?:the |full |whole )*"
    r"menu (?:of|for|from|at)"
    rf"|{_CAN_YOU}?(?:show|find|suggest|list)(?: me| us)?"
    rf"|{_WANT} to (?:see|look at)|(?:i m )?looking for"
    r"|do (?:you|they|u) have(?: any| some)?|(?:is|are) there(?: any| some)?|what|which"
)
_AFTER_LOOK = re.compile(
    r"(?:do (?:you|u) have|have you got|are (?:there|available)|(?:is|are) available|available"
    r"|dikhao|dikha do|dikhaiye|menu(?: please| card)?)"
)
_AFTER_ASK = re.compile(
    r"(?:(?:to|in|into) (?:my |the )?cart|chahiye|de do|dedo|dena|mangwa do|mangao"
    r"|(?:add |order )?(?:kar do|kardo|karo)|(?:add|order) (?:kar do|kardo|karo))"
)
_POLITE = re.compile(
    r"(?:please|pls|plz|genie|now|today|tonight|for me|for (?:lunch|dinner|breakfast)|thanks|bhai)"
)

_LIMIT = re.compile(
    r"\b(?:under|below|within|less than|upto|up to) (?:rs |inr )?(\d{2,5})\b"
    r"(?: (?:rs|rupees|bucks))?"
    r"(?! ?(?:min|km|cal|hour))"
)
_FAST = re.compile(r"\b(?:in|within|under) (\d{1,3}) ?min(?:ute)?s?\b")
_WHERE = re.compile(
    rf"\b(?:(?:from|at|of) )?((?!(?:and|from|at|of|the) )[a-z]+ {_PLACE}(?: \d{{1,3}})?)\b"
)
_CUISINES = {
    **{name.lower(): name for name in ("North Indian", "South Indian", "Chinese", "Seafood")},
    **dict.fromkeys(("dessert", "desserts", "sweets", "something sweet"), "Desserts"),
    **{"street food": "Street Food", "healthy": "Healthy"},
}
_CUISINE = re.compile(rf"\b(?:{'|'.join(sorted(_CUISINES, key=len, reverse=True))})\b")
_SPICE = {"spicy": "spicy", "mild": "mild"}
_GENERAL = {
    *("something", "anything", "some", "any", "dish", "dishes", "food", "item", "items"),
    *("option", "options", "the", "cheap", "cheapest", "best", "fastest", "top", "rated", "good"),
    *("plate", "plates", "of", "in"),
}
# These are only a part of the name of a cuisine, or mean something else as well.
_NO_FOOD = {"north", "south", "indian", "street", "light", "til", "chinese", "healthy", "sweet"}
_FOOD = {
    word for word in memory.FOODS | set(likeness._KIND_OF) if word.isalpha() and word.isascii()
} - _NO_FOOD


def _food(word: str) -> str | None:
    for form in (word, word.removesuffix("s"), word.removesuffix("es")):
        if form in _FOOD:
            return form
    return None


def _dishes(text: str) -> tuple[list[str], list[int | None], bool] | None:
    """The dishes in a text, how many of each, and whether it was more general than that. None if
    there is a word in it that we don't know."""
    dishes: list[str] = []
    counts: list[int | None] = []
    name: list[str] = []
    count, general = None, False

    def end() -> bool:
        nonlocal count, name
        if name == ["veg"]:
            return False  # a diet, not a dish
        if name:
            dishes.append(" ".join(name))
            counts.append(count)
            count, name = None, []
        return True

    for word in text.split():
        if word == "veg" and not name:
            name = ["veg"]
        elif food := _food(word):
            name.append(food)
        elif not end():
            return None
        elif word in _NUMBERS or word.isdigit():
            if count is not None:
                return None
            count = _NUMBERS.get(word) or int(word)
            if not 1 <= count <= 20:
                return None
        elif word in _GENERAL:
            general = True
        elif word not in ("and", ",", "aur"):
            return None
    if not end() or count is not None and count > 1:
        return None  # "add 2": of what?
    return dishes, counts, general


def _in_the_middle(message: str) -> tuple[str, str]:
    """What is between "can you show me" and "please", and what kind of wish that makes it."""
    text = re.sub(rf"^{_HELLO}", "", f"{message} ").strip()
    kind = ""
    for pattern, wish in ((_LOOKS, "menu"), (_ASKS, "order")):
        if found := re.match(rf"(?:{pattern.pattern})(?= |$)", text):
            text, kind = text[found.end() :].strip(), wish
            break
    ends = ((_AFTER_LOOK, "menu"), (_AFTER_ASK, "order"), (_POLITE, ""))
    cut = True
    while cut:
        cut = False
        for pattern, wish in ends:
            found = re.search(rf"(?:^| )(?:{pattern.pattern})$", text)
            if found:
                text, kind, cut = text[: found.start()].strip(), kind or wish, True
    return text, kind


def read(message: str, answers: bool = False) -> Request | None:
    """What a plain message asks for. None if it takes a model to tell. `answers`: Genie just asked
    something, or it's in the cart, so that "the naan" may be one to remove."""
    if not message.isascii() or len(message) > 200:
        return None
    text = re.sub(r"(\d),(\d{3})\b", r"\1\2", message.lower())
    text = re.sub(r"\bwhat's\b", "whats", text)
    text = re.sub(r"[^a-z0-9,]+", " ", text).replace(",", " , ")
    text = " ".join(text.split()).strip(" ,")
    for pattern, intent in ((_CART, "view_cart"), (_TRACK, "track"), (_CANCEL, "cancel")):
        if pattern.fullmatch(text):
            return Request(intent=intent, has_food_signal=False)
    if memory.read(message):  # "I'd like that, I love paneer": something to remember
        return None

    middle, kind = _in_the_middle(text)
    if not kind and answers:
        return None
    question = re.match(r"(?:what|which|is|are|do)\b", re.sub(rf"^{_HELLO}", "", text))
    if question and not re.search(r"\b(?:have|there|available|menu)\b", text):
        return None  # "what is a butter chicken?"
    if question and re.search(r"\bcart\b", text) or re.search(r"\bof the\b", middle):
        return None  # "is there a dosa in my cart?", "two of the dosas"
    request = Request(intent=kind or "order", has_food_signal=True)
    if fast := _FAST.search(middle):
        request.max_eta_minutes = int(fast[1])
        middle = _FAST.sub(" ", middle)
    if limit := _LIMIT.search(middle):
        request.max_total = int(limit[1])
        middle = _LIMIT.sub(" ", middle)
    where = _WHERE.findall(middle)
    middle = _WHERE.sub(" , ", middle)
    for word, taste in _SPICE.items():
        if re.search(rf"\b{word}\b", middle):
            request.spice = taste
            middle = re.sub(rf"\b{word}\b", " ", middle)
    if cuisines := _CUISINE.findall(middle):
        if len(cuisines) > 1:
            return None
        request.cuisine = _CUISINES[cuisines[0]]
        middle = _CUISINE.sub(" , ", middle)
    if (found := _dishes(middle)) is None:
        return None
    request.dishes, counts, general = found
    if request.cuisine and (request.dishes or where):
        return None
    if len(where) == 1:
        request.restaurant = where[0]
    if len(where) > 1 and not request.dishes:
        return None
    if len(request.dishes) == 1:
        request.quantity = counts[0] if (counts[0] or 1) > 1 else None
    limited = request.max_total or request.max_eta_minutes
    if where and not request.dishes:
        if general or limited or request.spice:
            return None
        request.intent = "menu"
    if not (request.dishes or request.cuisine or request.spice or where or limited):
        return None
    return request
