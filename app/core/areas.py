"""Which area of the city an address is in, for the delivery time.

Looked up in our own list (areas.txt), so nobody's address goes to a map service. An address we
can't place gives None: better the middle of the city, and saying so, than a wrong guess.
"""

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Area:
    name: str
    lat: float
    lng: float


@dataclass(frozen=True)
class _Names:
    """The names of one city. `areas` goes by the name without spaces. None: we have no point."""

    areas: dict[str, Area | None]
    weak: set[str]
    pattern: re.Pattern


# "Baner Road" can be far from Baner, and "Powai Heights" from Powai.
_ROAD = (
    r"(?:road|marg|street|salai|highway|expressway|flyover|bypass)(?![a-z])(?! (?:no|number|\d))"
)
_NOT_THERE = re.compile(
    rf" (?:(?:main|link|high|inner|outer|ring|service|cross) )*{_ROAD}"
    r"| (?:view|heights|residency|apartments?|apts?|towers?|enclave|villas?|mansion|hotel"
    r"|restaurant)(?![a-z])"
)
_MAYBE_ROAD = re.compile(rf"(?: [a-z]+){{1,2}} {_ROAD}")  # "Bandra Station Road"
_NEAR = re.compile(r"(?:^| )(?:near|nr|opp|opposite|behind|beside|next to|off|towards)(?: the)? $")
_COMMON = {"airport", "camp", "fort", "majestic", "lokhandwala"}  # also in the names of buildings


def _plain(text: str) -> str:
    """Lower case, with only letters, digits, single spaces, and commas between the parts."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[,;\n]+", " , ", text.replace("'", ""))
    text = re.sub(r"[^a-z0-9,]+", " ", text)
    return re.sub(r"\brd\b", "road", text)


def _spellings(name: str) -> list[str]:
    """The name, and for "Bandra West" also "Bandra W"."""
    short = re.sub(r" (E|W)(?:ast|est)$", r" \1", name)
    return [name] if short == name else [name, short]


def _as_pattern(name: str) -> str:
    """Spaces may be left out, and capitals may have them: "HSRLayout", "H S R Layout". So may
    "nagar": "Jaya Nagar"."""
    words = [" ?".join(word) if word.isupper() else word for word in name.split()]
    pattern = re.sub(r"(?<=[a-z])nagar\b", " ?nagar", " ?".join(words).lower())
    return pattern + (r"(?!\d)" if name[-1].isdigit() else "")


def _read(lines: list[str]) -> _Names:
    areas, weak, patterns = {}, set(), {}
    for line in lines:
        if line.startswith("- "):
            area, names = None, line[2:].split(" / ")
        else:
            lat, lng, rest = line.split(" ", 2)
            names = rest.split(" / ")
            area = Area(names[0], float(lat), float(lng))
        for name in (each for given in names for each in _spellings(given)):
            key = name.replace(" ", "").lower()
            areas[key] = area
            # "Saki Naka" also finds "Sakinaka", but not the other way round.
            patterns[key] = max(patterns.get(key, ""), _as_pattern(name), key=len)
            if key in _COMMON or len(key) == 2 or name.endswith((" Road", " Street")):
                weak.add(key)
    longest_first = "|".join(patterns[key] for key in sorted(patterns, key=len, reverse=True))
    return _Names(areas, weak, re.compile(rf"(?<![a-z])(?:{longest_first})(?![a-z])"))


def _read_all() -> dict[str, _Names]:
    cities: dict[str, list[str]] = {}
    for line in Path(__file__).with_name("areas.txt").read_text(encoding="utf-8").splitlines():
        if line.startswith("["):
            lines = cities[line.strip("[]")] = []
        elif line and not line.startswith("#"):
            lines.append(line)
    return {city: _read(lines) for city, lines in cities.items()}


_CITIES = _read_all()


def in_city(city: str) -> list[Area]:
    return list({area for area in _CITIES[city].areas.values() if area})


def find(address: str, city: str) -> Area | None:
    """The area that an address names. Of several the first, as an address goes from small to large:
    "Pali Hill, Bandra West". What is only near it, or may be a street, counts if nothing else does.
    """
    names = _CITIES[city]
    text = _plain(address)
    found: list[tuple[int, int, Area]] = []
    street_from = -1  # where a street's name starts, if one does: "Andheri Kurla Road"
    for match in reversed(list(names.pattern.finditer(text))):
        rest = text[match.end() :]
        if _NOT_THERE.match(rest) or street_from == match.end() + 1:
            street_from = match.start()
            continue
        key = match[0].replace(" ", "")
        if area := names.areas[key]:
            if _NEAR.search(text[: match.start()]):
                doubt = 2
            else:
                doubt = 1 if key in names.weak or _MAYBE_ROAD.match(rest) else 0
            found.append((doubt, match.start(), area))
    return min(found, key=lambda each: each[:2])[2] if found else None
