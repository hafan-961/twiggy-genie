"""Puts misspelled everyday words right, for the checks that go by words.

Whether to show, ask or add depends on words, so "list me all restaurents" has to do the same as
with "restaurants". Only words that we look for are put right, never a dish or a restaurant. The
model reads the message as it was typed.
"""

import re

from app.agent.remembering import TELLING
from app.agent.wording import SAYS_NOTHING
from app.core import memory

# What a misspelled word may stand for
_WORDS = (
    "again allergic allergy another anything available below best breakfast budget cancel cart "
    "cheap cheaper cheapest checkout choice choose confirm continue delete delivery different "
    "dinner dish dishes everything fastest favourite highest hungry instead limit list lowest "
    "lunch menu minutes nearby option options order others please price proceed quick quickest "
    "rated recommend recommendation recommendations remove replace restaurant restaurants review "
    "show snack something spicy suggest suggestion suggestions surprise total track under usual "
    "vegetarian whatever which within without"
)
# Too short to guess, or too far off: how people write these in a chat
_SHORT = {
    **{"abt": "about", "ad": "add", "giv": "give", "hte": "the", "teh": "the", "wanna": "want"},
    **{"lst": "list", "menue": "menu", "mnu": "menu", "odr": "order", "othr": "other"},
    **{"rec": "recommend", "reco": "recommend", "recos": "recommendations", "sho": "show"},
    **{"shw": "show", "smth": "something", "sth": "something", "wat": "what", "wht": "what"},
    **{"wich": "which", "wnt": "want", "resto": "restaurant", "restos": "restaurants"},
    **{"brkfst": "breakfast", "chkout": "checkout"},
}
# Two of these may have run together, as in "somelunch" and "addto cart"
_JOINED = (
    "a add all and any anything breakfast can cart cheap checkout dinner dishes food for get give "
    "have i in is it list lunch me menu more my need no of ok one order place please review show "
    "snack some something spicy suggest the this to want with yes you your"
)
# Right as they are, though they look like one of ours. tests/test_spelling.py has more.
_ORDINARY = (
    "allergen allergens anyone beat blow border bothers breaks breast buffet card chance chaos "
    "chapter chase cheer cheers choco chops chosen chow close conform delivered difference dine "
    "faster forget forgive gain grated high higher hunger inner into last launch least lose lost "
    "loves lower minus mothers near nearly offers optional peace pleasure pride prince process "
    "processed preview produced proved punch rate rates remote restart sack shack shoe slowest "
    "snow someone soothing sorting suggests took trick truck wherever whoever "
    # Food that isn't on our menus, and Hindi
    "candle camel cancer chaap chai inme lassi mera mere meri smoothie smoothies"
)
_OURS, _PARTS = tuple(_WORDS.split()), frozenset(_JOINED.split())
_KNOWN = frozenset(
    " ".join([_WORDS, _JOINED, _ORDINARY, SAYS_NOTHING, TELLING, *_SHORT.values()]).split()
)

_ALIKE = ("cks", "sz", "vw", "gj", "bp", "dt", "mn")
_ROWS = {"qwertyuiop": 0, "asdfghjkl": 0.25, "zxcvbnm": 0.75}  # and how far each is to the right
_KEYS = {
    letter: (place + right, row)
    for row, (letters, right) in enumerate(_ROWS.items())
    for place, letter in enumerate(letters)
}


def _slips(typed: str, meant: str) -> bool:
    """Whether one letter is easily typed for the other: the next key, or one that sounds alike."""
    if {typed, meant} <= set("aeiouy") or any({typed, meant} <= set(a) for a in _ALIKE):
        return True
    (x, row), (x_meant, row_meant) = _KEYS[typed], _KEYS[meant]
    return abs(x - x_meant) <= 1 and abs(row - row_meant) <= 1


def _mistakes(word: str, ours: str) -> int:
    """How many letters were left out, typed too many, swapped with the next, or mistaken for one
    another. A letter that nobody types by mistake counts as three."""
    before, last = [], list(range(len(ours) + 1))
    for i, x in enumerate(word, 1):
        now = [i]
        for j, y in enumerate(ours, 1):
            other = 0 if x == y else 1 if _slips(x, y) else 3
            fewest = min(last[j] + 1, now[-1] + 1, last[j - 1] + other)
            if i > 1 and j > 1 and x == ours[j - 2] and y == word[i - 2]:
                fewest = min(fewest, before[j - 2] + 1)
            now.append(fewest)
        before, last = last, now
    return last[-1]


def _closest(word: str) -> str | None:
    """The word of ours that this one must be. A longer word can have more mistakes in it."""
    found = []
    for ours in _OURS:
        most = 1 if len(ours) < 6 else 2 if len(ours) < 9 else 3
        if word.startswith(ours) or abs(len(ours) - len(word)) > most:
            continue  # "reviews" and "cancelled" are words of their own
        mistakes = _mistakes(word, ours)
        # People get the first letter right, or else only that one is wrong: "apicy".
        if mistakes <= (most if word[0] == ours[0] else 1):
            found.append((mistakes, ours))
    return min(found)[1] if found else None


def _apart(word: str) -> str | None:
    for end in range(1, len(word)):
        if {word[:end], word[end:]} <= _PARTS:
            return f"{word[:end]} {word[end:]}"
    return None


def _put_right(match: re.Match[str]) -> str:
    word = match[0].lower()
    if word in _SHORT:
        return _SHORT[word]
    if len(word) < 4 or word in _KNOWN or memory.food_words(word):
        return match[0]
    return _apart(word) or _closest(word) or match[0]


def put_right(message: str) -> str:
    """ "List me all restaurents" becomes "List me all restaurants"."""
    return re.sub(r"[a-zA-Z]+", _put_right, message)
