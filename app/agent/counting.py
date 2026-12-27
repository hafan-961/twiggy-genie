"""How many of what is in the cart a message asks for: "make it two", "one more", "2 kar do",
"make the paneer three and remove the naan".

Models lose such changes, or say that they made them. So when the words are plain, code makes the
change. When they aren't, the model does, and code checks the part that it understood.
"""

import difflib
import re
from dataclasses import dataclass, field

from app.core import rules

_NUMBERS = {
    **{"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8},
    **{"nine": 9, "ten": 10, "twelve": 12, "ek": 1, "teen": 3, "tin": 3, "char": 4, "chaar": 4},
    **{"panch": 5, "paanch": 5, "chhe": 6, "saat": 7, "aath": 8, "nau": 9, "das": 10},
    **{
        "एक": 1,
        "तीन": 3,
        "चार": 4,
        "पांच": 5,
        "पाँच": 5,
        "छह": 6,
        "सात": 7,
        "आठ": 8,
        "नौ": 9,
        "दस": 10,
    },
}
_TWO = {"do", "दो"}  # also "give", and in English "do"
_TWO_BEFORE = {
    *("kar", "kardo", "karo", "karlo", "order", "plate", "plates", "piece", "pieces", "aur"),
    *("chahiye", "de", "dedo", "dena", "dijiye", "कर", "ऑर्डर", "प्लेट", "और", "चाहिए"),
}
_MORE = {"more", "another", "extra", "aur", "और"}
_EVERY = {"both", "all", "each", "every", "everything", "dono", "sab", "sabhi", "दोनों", "सब"}
# These change nothing about what is asked
_AROUND = {
    *("yes", "yeah", "yep", "sure", "ok", "okay", "no", "nope", "please", "pls", "plz", "genie"),
    *(
        "make",
        "it",
        "that",
        "them",
        "these",
        "those",
        "this",
        "the",
        "to",
        "of",
        "i",
        "want",
        "need",
    ),
    *("get", "give", "me", "just", "only", "now", "then", "actually", "instead", "for", "people"),
    *("can", "could", "you", "we", "have", "will", "ll", "d", "like", "would", "my", "our", "a"),
    *(
        "change",
        "set",
        "update",
        "increase",
        "reduce",
        "quantity",
        "qty",
        "plate",
        "plates",
        "piece",
    ),
    *(
        "pieces",
        "order",
        "in",
        "cart",
        "times",
        "x",
        "sorry",
        "wait",
        "but",
        "same",
        "be",
        "should",
    ),
    *("haan", "han", "haa", "ha", "ji", "nahi", "nahin", "bhai", "kar", "kardo", "karo", "karlo"),
    *("karna", "de", "do", "dedo", "dena", "dijiye", "chahiye", "isko", "ise", "sirf", "bas"),
    *("ko", "ka", "ki", "ke", "wala", "wali", "mein", "hai", "bana", "lo", "dijiyega", "kijiye"),
    *("हाँ", "हां", "जी", "नहीं", "कर", "दो", "दीजिए", "करो", "चाहिए", "इसे", "इसको", "को", "प्लेट"),
    *("का", "की", "के", "ऑर्डर", "सिर्फ़", "प्लीज", "दे", "लो"),
}
_REMOVES = {
    *(
        "remove",
        "delete",
        "drop",
        "cancel",
        "hata",
        "hatao",
        "nikal",
        "nikalo",
        "nikaal",
        "nikaalo",
    ),
    *("हटा", "हटाओ", "निकाल", "निकालो"),
}
_AFTER_REMOVE = {"from", "out", "off", "away", "se", "से"}
# "... and place the order": they still get to see the bill, and that needs their yes.
_ORDERS_IT = {"place", "confirm", "checkout", "proceed", "go", "ahead", "thanks", "thank"}


@dataclass(frozen=True)
class Count:
    number: int
    more: bool = False  # on top of what there is
    every: bool = False  # of each dish

    def of(self, now: int) -> int:
        return now + self.number if self.more else self.number


@dataclass
class Changes:
    """What a message asks for of the dishes in the cart."""

    counts: dict[str, int] = field(default_factory=dict)  # dish id -> how many. 0 takes it out
    whole: bool = False  # it asks for nothing else


def _tokens(text: str) -> list[str]:
    return re.findall(r"\d+|[a-z]+|[\u0900-\u0963]+", text.lower())


def _numbers(tokens: list[str]) -> list[tuple[int, int]]:
    """(place, number) of each number in there."""
    found = []
    for place, word in enumerate(tokens):
        before = tokens[place - 1] if place else ""
        after = tokens[place + 1] if place + 1 < len(tokens) else ""
        if word.isdigit():
            found.append((place, int(word)))
        elif word == "one" and before in ("this", "that", "the", "same", "no", "which"):
            continue
        elif word in _NUMBERS:
            found.append((place, _NUMBERS[word]))
        elif word in _TWO and after in _TWO_BEFORE and before not in ("kar", "कर", "de", "दे"):
            found.append((place, 2))
    return found


def _count(tokens: list[str]) -> tuple[Count | None, list[str]]:
    """The count, and the other words. No count if there are none or several."""
    numbers = _numbers(tokens)
    if len(numbers) > 1:
        return None, tokens
    more = bool(_MORE & set(tokens))
    rest = [word for place, word in enumerate(tokens) if (place, 0) not in numbers]
    if numbers:
        [(at, number)] = numbers
        rest = [word for place, word in enumerate(tokens) if place != at]
    elif more and {"another", "more", "extra"} & set(tokens):
        number = 1
    else:
        return None, tokens
    if not 1 <= number <= 50:
        return None, tokens
    every = bool(_EVERY & set(rest))
    return Count(number, more, every), [w for w in rest if w not in _MORE | _EVERY]


def only_count(message: str) -> Count | None:
    """ "2 kar do", "yes, two please", "one more": a number, and not a word about which dish."""
    count, rest = _count(_tokens(message))
    if not count or not set(rest) <= _AROUND | ({"add"} if count.more else set()):
        return None
    # "Any more?" and "more please" are about seeing others
    said = bool(_numbers(_tokens(message))) or "another" in message.lower()
    return count if said and not message.rstrip().endswith("?") else None


def _alike(word: str, other: str) -> bool:
    word, other = word.removesuffix("s"), other.removesuffix("s")
    if word == other:
        return True
    return len(word) > 3 and difflib.SequenceMatcher(None, word, other).ratio() >= 0.8


def _which(tokens: list[str], items: list[dict]) -> tuple[list[dict], list[str]]:
    """The lines of the cart that these words name best, and the words that are left."""
    best, most, said = [], 0, set()
    for item in items:
        name = rules.dish_kind(item["name"]).lower().split()
        hit = {word for word in tokens if any(_alike(word, part) for part in name)}
        if len(hit) > most:
            best, most, said = [item], len(hit), hit
        elif hit and len(hit) == most:
            best.append(item)
            said |= hit
    return best, [word for word in tokens if word not in said]


def of_the_one(message: str, dish_id: str) -> Changes:
    """The same for "make the one 2" or "remove the one", which names a single dish otherwise."""
    said = re.sub(r"\b(?:the )?ones?\b(?= |$)|\b(?:from|at)\b", " ", message.lower())
    if count := only_count(said):
        return Changes({dish_id: count.number}, not count.more)
    tokens = set(_tokens(said))
    if tokens & _REMOVES and tokens <= _REMOVES | _AROUND | _AFTER_REMOVE:
        return Changes({dish_id: 0}, True)
    return Changes()


def changes(message: str, items: list[dict]) -> Changes:
    """What the message plainly asks for of the dishes in the cart, one part at a time."""
    asked = Changes(whole=True)
    if message.rstrip().endswith("?"):
        return Changes()
    parts = re.split(
        r"[,.;!]+|\b(?:and|but|then|aur|phir)\b|(?<!\S)(?:और|फिर)(?!\S)", message.lower()
    )
    for part in parts:
        tokens = _tokens(part)
        named, rest = _which(tokens, items)
        if not named:
            if not set(tokens) <= _AROUND | _ORDERS_IT:
                asked.whole = False
            continue
        if len(named) > 1:
            asked.whole = False
            continue
        [item] = named
        now = item["quantity"]
        count, others = _count(rest)
        removes = _REMOVES & set(rest) or {"take", "out"} <= set(rest)
        if count and not removes:
            fine = _AROUND | ({"add"} if count.more else set())
            if set(others) <= fine and not count.every:
                asked.counts[item["dish_id"]] = count.of(now)
                continue
        elif removes and not count and set(rest) <= _AROUND | _REMOVES | _AFTER_REMOVE | {"take"}:
            asked.counts[item["dish_id"]] = 0
            continue
        asked.whole = False
    asked.whole = asked.whole and bool(asked.counts)
    return asked


def count_in(text: str) -> int | None:
    """The only number in a piece of text: "add 2 butter chicken from"."""
    numbers = [number for _, number in _numbers(_tokens(text)) if 1 <= number <= 50]
    return numbers[0] if len(numbers) == 1 else None


def named_in(text: str, items: list[dict]) -> list[dict]:
    """The dishes of which a text has the whole name, without the size: "the butter chicken"."""
    said = _tokens(text)
    return [
        item
        for item in items
        if all(
            any(_alike(word, part) for word in said)
            for part in _tokens(rules.dish_kind(item["name"]))
        )
    ]


def closest(text: str, items: list[dict]) -> tuple[list[dict], str]:
    """The dishes that a text names best, "the brownie" for a Chocolate Brownie, and what is left
    of the text."""
    # "Is the butter chicken nut free?" asks about nuts, not about a Peanut Chikki.
    named, rest = _which([word for word in _tokens(text) if len(word) > 2], items)
    return named, " ".join(rest)
