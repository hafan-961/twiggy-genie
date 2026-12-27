"""Taking back what someone didn't want in this chat: "dairy is fine again", "stop avoiding soy",
"remove the no gluten option".

Only plain words do that, never a model's guess, and only for what the chat leaves out now. What is
in the profile stays there. If in doubt the answer is no, and the dish stays hidden."""

import re
from collections.abc import Iterable
from dataclasses import dataclass

from app.core import allergens

# Words that stand for a whole label. "Almonds are fine" says nothing about cashews, and "cheese is
# fine" nothing about milk.
_WHOLE = {
    **dict.fromkeys(("dairy", "milk", "lactose", "doodh", "dudh"), ("dairy",)),
    **dict.fromkeys(("gluten", "wheat"), ("gluten",)),
    **dict.fromkeys(("soy", "soya", "soybean", "soyabean"), ("soy",)),
    **dict.fromkeys(("peanut", "groundnut", "moongfali", "mungfali"), ("peanut",)),
    **{"tree nut": ("tree_nut",), "nut": ("peanut", "tree_nut")},
    **dict.fromkeys(("egg", "anda", "ande"), ("egg",)),
    **{"shellfish": ("shellfish",), "fish": ("fish",), "seafood": ("shellfish", "fish")},
}

_AGAIN = r"(?: (?:again|now|too|also|back|as well|for me|with me|by me|to eat|in this chat|ab))*"
_FINE = r"(?:fine|ok|okay|allowed|alright|all right|no problem|not a problem)"
_AVOID = r"(?:avoid|avoiding|leave out|leaving out|hide|hiding|exclude|excluding|skip|skipping)"
_NO_NEED = r"(?:stop|don't|do not|dont|no need to|(?:you )?(?:don't|dont|do not) (?:need|have) to)"
_TAKE_AWAY = (
    r"(?:remove|delete|clear|cancel|undo|lift|turn off|switch off|take off|get rid of|reset)"
)
_RULE = r"(?:option|filter|restriction|rule|limit|tag|label|chip|preference|condition)s?"
_NOT = r"(?:no need(?: of| for)?|no|without|avoid|don't need|dont need)"
_WHAT = r"(?P<what>.+?)"

_ONE = [
    re.compile(pattern + _AGAIN)
    for pattern in (
        rf"{_WHAT}(?:(?: is| are|'s) (?:now |also )?| ){_FINE}",
        rf"(?:i|we) (?:can|could|do|will) (?:now |also |again )?(?:have|eat|take) {_WHAT}",
        rf"{_NO_NEED} {_AVOID} {_WHAT}",
        rf"(?:it )?(?:doesn't|does not|doesnt|don't|dont|do not)(?: have to| need to| need)"
        rf"(?: be)? {_WHAT}[ -]free",
        rf"(?:allow|include|bring back|add back|unhide|unblock) {_WHAT}",
        rf"(?:show|give)(?: me)? {_WHAT} (?:again|back|too|also|as well)",
        rf"(?:i|we) (?:need|want) {_WHAT} (?:again|back|now|products?)",
        rf"{_TAKE_AWAY} {_NOT} {_WHAT}(?: {_RULE})?",
        rf"{_TAKE_AWAY} {_RULE} (?:of|for) (?:{_NOT} )?{_WHAT}",
        rf"{_TAKE_AWAY} {_WHAT}(?:[ -]free)? {_RULE}",
        rf"{_WHAT} (?:chalega|chalegi|chalta hai|theek hai|thik hai)",
    )
]
_ALL = re.compile(
    rf"(?:{_TAKE_AWAY}|no) (?:(?:all|every|these|those|of|food) )*"
    r"(?:option|filter|restriction|rule|tag|label|chip|condition)s?(?: now)?"
    rf"|(?:i|we) (?:can|could) (?:now )?eat (?:everything|anything) (?:again|now)"
    rf"|{_NO_NEED} {_AVOID} (?:anything|everything)" + _AGAIN
)
_DIET = r"(?:(?:only |just |pure )*(?:veg(?:etarian)?|jain)(?: food| dishes)?(?: only)?)"
_NOT_ONLY_VEG = re.compile(
    rf"(?:it )?(?:doesn't|does not|doesnt|don't|dont) (?:have|need) to be {_DIET}"
    rf"|not (?:only|just) veg(?:etarian)?(?: food| dishes)?"
    rf"|(?:stop|don't|dont|do not) (?:show|showing)(?: me)? (?:only|just) veg(?:etarian)?.*"
    rf"|{_TAKE_AWAY} (?:the )?{_DIET} {_RULE}"
    rf"|(?:non[ -]?veg|meat)(?: food)?(?: is| are)? {_FINE}{_AGAIN}"
)
_POLITE = r"(?:please|pls|plz|ok|okay|now|actually|genie|hi|hey|hello|so|and|yes|can you|could you)"
_AROUND = re.compile(rf"^(?:{_POLITE} )+| (?:please|pls|plz|genie|thanks|thank you)$")
_SMALL = {
    *("a", "all", "any", "food", "foods", "item", "items", "dish", "dishes", "product", "products"),
    *("stuff", "things", "the", "my", "that", "with", "some", "both", "eating"),
}
_BETWEEN = re.compile(r",|&|\+|/| (?:and|or|nor|aur|ya) ")


@dataclass(frozen=True)
class Allowed:
    """What counts no longer."""

    allergens: tuple[str, ...] = ()
    diet: bool = False  # "it doesn't have to be vegetarian"


def _tidy(text: str) -> str:
    text = allergens.join_split_words(text.lower().replace("’", "'")).replace("_", " ")
    text = re.sub(r"[\s.!;]+$", "", re.sub(r"[\"()]", " ", text))
    # A full stop isn't nothing: "no. gluten free" must not become one phrase.
    text = " ".join(re.sub(r"\s*[,.!;:]+\s*(?:and\s+)?", " and ", text).split())
    while (shorter := _AROUND.sub("", text)) != text:
        text = shorter
    return re.sub(r"\b(?:the|my|that) ", "", text)


def _single(word: str) -> str:
    return word.removesuffix("s") if word not in _WHOLE else word


def _named(what: str, avoided: Iterable[str], of_a_rule: bool) -> set[str] | None:
    """Which of the avoided ones they name. None if there is a word we can't place."""
    names = {_single(name.lower().replace("_", " ")): name for name in avoided}
    found: set[str] = set()
    for part in _BETWEEN.split(what):
        words = " ".join(word for word in part.split() if word not in _SMALL)
        words = words.removeprefix("no ") if of_a_rule else words
        if not words:
            continue
        word = _single(words)
        if word in names:
            found.add(names[word])
        elif word in _WHOLE:
            found |= {name for name in avoided if name in _WHOLE[word]}
        else:
            return None
    return found


def read(message: str, avoided: Iterable[str], diet: bool) -> Allowed | None:
    """`avoided`: what is left out now, by the name on the label. `diet`: whether this chat has
    one of its own. None if the message is about something else too, or about nothing we avoid."""
    avoided = tuple(avoided)
    if "?" in message or not (avoided or diet):
        return None
    text = _tidy(message)
    if _ALL.fullmatch(text):
        return Allowed(avoided, diet)
    if diet and _NOT_ONLY_VEG.fullmatch(text):
        return Allowed(diet=True)
    for pattern in _ONE:
        match = pattern.fullmatch(text)
        # "Remove the no soy and no egg option", but "no dairy is fine" takes nothing back.
        of_a_rule = pattern.pattern.startswith(_TAKE_AWAY)
        if match and (found := _named(match["what"], avoided, of_a_rule)):
            return Allowed(tuple(name for name in avoided if name in found))
    return None
