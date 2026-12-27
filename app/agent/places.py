"""Which dish from which restaurant: "butter chicken from Dosa Co and Chaat House".

People leave out the number of a restaurant's name, and models read only one restaurant, so code
looks for the names in the message.
"""

import difflib
import re
from dataclasses import dataclass

from app.agent.counting import count_in


@dataclass(frozen=True)
class Spot:
    """A restaurant in a message."""

    start: int
    end: int
    names: tuple[str, ...]  # several, if two in the city are called that


def without_number(name: str) -> str:
    """ "Dosa Co 25" is what people call "Dosa Co"."""
    return re.sub(r"\s+\d+$", "", name)


def is_called(name: str, said: str) -> bool:
    return without_number(name).lower() == " ".join(said.lower().split())


def _same(said: list[str], base: list[str]) -> bool:
    """ "Chat house" is Chaat House, but "sweet co" isn't Sweet Corner."""
    return all(
        word == part
        or min(len(word), len(part)) > 3
        and word[0] == part[0]
        and difflib.SequenceMatcher(None, word, part).ratio() >= 0.85
        for word, part in zip(said, base, strict=True)
    )


def spots(message: str, names: list[str]) -> list[Spot]:
    """The restaurants that a message names, in its order. Not one with a number that we don't
    know: "Dosa Co 99" isn't Dosa Co 25."""
    words = list(re.finditer(r"[a-z]+|\d+", message.lower()))
    bases: dict[tuple[str, ...], list[str]] = {}
    for name in names:
        bases.setdefault(tuple(without_number(name).lower().split()), []).append(name)
    found, place = [], 0
    while place < len(words):
        for base, called in bases.items():
            said = words[place : place + len(base)]
            if len(said) < len(base) or not _same([word[0] for word in said], list(base)):
                continue
            end = place + len(base)
            if end < len(words) and words[end][0].isdigit():
                number = words[end][0]
                exact = [name for name in called if name.endswith(f" {number}")]
                # In "from Dosa Co 2 naan", the 2 is how many.
                next_to_it = message[said[-1].end() : words[end].start()].strip() == ""
                if exact and next_to_it:
                    called, end = exact, end + 1
                elif next_to_it and end + 1 >= len(words):
                    continue
            found.append(Spot(said[0].start(), words[end - 1].end(), tuple(called)))
            place = end - 1
            break
        place += 1
    return found


def _names(text: str, dish: str) -> bool:
    """Whether the text has every word of the dish, however it is spelled."""
    said = re.findall(r"[a-z]+", text.lower())
    if dish.lower().replace(" ", "") in "".join(said):
        return True
    return all(
        difflib.get_close_matches(word, said, n=1, cutoff=0.8) for word in dish.lower().split()
    )


@dataclass(frozen=True)
class Wish:
    dish: str
    spot: Spot
    quantity: int


def wishes(message: str, dishes: list[str], found: list[Spot]) -> tuple[list[Wish], list[str]]:
    """Each dish with the restaurant it should be from, and the dishes without one. A restaurant
    without a dish of its own gets those of the one before."""
    edges = [0, *(edge for spot in found for edge in (spot.start, spot.end)), len(message)]
    gaps = [message[edges[i] : edges[i + 1]] for i in range(0, len(edges), 2)]
    # "Chaat" was only a part of "Chaat House".
    dishes = [dish for dish in dishes if any(_names(gap, dish) for gap in gaps)]
    # "From Dosa Co a naan, and from Chaat House a dosa": there the dish comes after it.
    after = not any(_names(gaps[0], dish) for dish in dishes)
    own, rest = (gaps[1:], gaps[0]) if after else (gaps[:-1], gaps[-1])
    # "From Dosa Co and Chaat House, a naan": there the first one gets those of the second.
    pairs = list(zip(found, own, strict=True))[:: -1 if after else 1]
    counts = [count_in(gap) for gap in own]
    # "2 butter chicken from Dosa Co and Chaat House": one from each
    with_dish = sum(any(_names(gap, dish) for dish in dishes) for gap in own)
    shared = len(found) > 1 and with_dish == 1 and [n for n in counts if n] == [len(found)]
    asked, last, count = [], [], None
    for spot, gap in pairs:
        named = [dish for dish in dishes if _names(gap, dish)]
        if named:
            last, count = named, None if shared else count_in(gap)
        elif said := count_in(gap):  # "... and 2 from Chaat House"
            count = said
        asked += [Wish(dish, spot, count or 1) for dish in last]
    asked.sort(key=lambda wish: wish.spot.start)
    taken = {wish.dish for wish in asked}
    left = [dish for dish in dishes if dish not in taken and (after or _names(rest, dish))]
    return asked, left
