"""What suits this moment: the time of day in India, and the weather in someone's city.

This only decides what comes first, and why. It never hides or allows a dish: diet, allergies,
opening hours and limits are checked elsewhere, as always. The clock and the weather are given, so
that tests can set them.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from app.core import rules

Time = Literal["morning", "lunch", "snack", "dinner", "night"]
Weather = Literal["rainy", "hot", "cold", "mild"]  # mild: nothing special
Occasion = str  # one of either, but not "mild"

# When each part of the day starts. The last one goes on until the first.
_STARTS: tuple[tuple[int, Time], ...] = (
    (5, "morning"),
    (11, "lunch"),
    (16, "snack"),
    (19, "dinner"),
    (23, "night"),
)
ENOUGH = 3  # kinds of dishes, to fill a row on the start screen
MOST = 8

# The World Meteorological Organization's codes for drizzle, rain, showers and thunderstorms
_RAIN = {*range(51, 68), 80, 81, 82, *range(95, 100)}
HOT, COLD = 35, 15  # degrees Celsius, as it feels

_BIRYANIS = (
    "Hyderabadi Chicken Biryani",
    "Veg Dum Biryani",
    "Paneer Biryani",
    "Mutton Biryani",
    "Egg Biryani",
)
_CURRIES = (
    *("Paneer Butter Masala", "Dal Makhani", "Butter Chicken", "Kadai Paneer", "Rogan Josh"),
)
_STREET = ("Pav Bhaji", "Vada Pav", "Pani Puri", "Bhel Puri", "Dabeli", "Chicken Kathi Roll")
# What goes with each, by cuisine, the most typical first. No city has every cuisine, so each has
# something for all six (tests/test_moment.py counts them).
SUITS: dict[Occasion, dict[str, tuple[str, ...]]] = {
    "morning": {
        "South Indian": (
            *("Idli Sambar", "Masala Dosa", "Rava Upma", "Medu Vada", "Mysore Masala Dosa"),
        ),
        "North Indian": ("Aloo Paratha", "Chole Bhature"),
    },
    "lunch": {
        "Seafood": ("Veg Thali", "Prawn Curry"),
        "Biryani": _BIRYANIS,
        "North Indian": ("Chole Bhature", "Jeera Rice", *_CURRIES),
        "South Indian": ("Lemon Rice", "Chettinad Chicken"),
        "Healthy": ("Grilled Chicken Bowl", "Quinoa Salad"),
        "Chinese": ("Schezwan Fried Rice", "Egg Fried Rice"),
    },
    "snack": {
        "Street Food": _STREET,
        "South Indian": ("Medu Vada", "Masala Dosa"),
        "Healthy": ("Sprouts Chaat",),
    },
    "dinner": {
        "North Indian": _CURRIES,
        "Biryani": _BIRYANIS,
        "Seafood": ("Veg Thali", "Prawn Curry", "Crab Masala"),
        "South Indian": ("Chettinad Chicken", "Masala Dosa"),
        "Healthy": ("Millet Khichdi", "Grilled Chicken Bowl"),
        "Chinese": ("Veg Hakka Noodles", "Kung Pao Chicken"),
    },
    "night": {
        "Healthy": ("Millet Khichdi", "Quinoa Salad", "Sprouts Chaat", "Paneer Tikka Salad"),
        "South Indian": ("Idli Sambar", "Rava Upma", "Lemon Rice"),
        "North Indian": ("Jeera Rice",),
        "Street Food": ("Bhel Puri",),
    },
    "rainy": {
        "Street Food": _STREET,
        "South Indian": ("Medu Vada", "Masala Dosa"),
        "Healthy": ("Sprouts Chaat",),
        "Seafood": ("Fish Fry",),
        "Chinese": ("Veg Manchurian", "Chilli Paneer"),
    },
    "hot": {
        "Healthy": ("Quinoa Salad", "Sprouts Chaat", "Paneer Tikka Salad"),
        "Desserts": ("Fruit Custard", "Rasmalai"),
        "Street Food": ("Bhel Puri",),
        "South Indian": ("Lemon Rice", "Idli Sambar"),
    },
    "cold": {
        "North Indian": _CURRIES,
        "Biryani": _BIRYANIS,
        "South Indian": ("Chettinad Chicken",),
        "Seafood": ("Prawn Curry", "Crab Masala"),
        "Healthy": ("Millet Khichdi",),
        "Desserts": ("Gulab Jamun",),
    },
}
_KINDS = {what: frozenset().union(*kinds.values()) for what, kinds in SUITS.items()}

# On the start screen, above dishes that all suit it
_TITLES = {
    "morning": "Good for breakfast",
    "lunch": "Good for lunch",
    "snack": "Good for a snack",
    "dinner": "Good for dinner",
    "night": "Light, for late at night",
    "rainy": "It's raining in {city}",
    "hot": "It's hot in {city}",
    "cold": "It's cold in {city}",
}
# In the chat, above a list that starts with them. hindi.py has a rule for each sentence.
_NOW = {
    "morning": "It's breakfast time, so breakfast dishes come first",
    "lunch": "It's lunchtime, so lunch dishes come first",
    "snack": "It's snack time, so snacks come first",
    "dinner": "It's dinner time, so dinner dishes come first",
    "night": "It's late, so light dishes come first",
    "rainy": "It's raining in {city}, so chaat and hot snacks come first",
    "hot": "It's hot in {city}, so light and cool dishes come first",
    "cold": "It's cold in {city}, so warming dishes come first",
}
# The same if they named it themselves: then we don't say that it's so.
_ASKED = {
    "morning": "These are good for breakfast",
    "lunch": "These are good for lunch",
    "snack": "These are good for a snack",
    "dinner": "These are good for dinner",
    "night": "These are light, for late at night",
    "rainy": "Chaat and hot snacks go well with rain",
    "hot": "Light and cool dishes go well with a hot day",
    "cold": "Warming dishes go well with a cold day",
}


@dataclass(frozen=True)
class Moment:
    time: Time
    weather: Weather | None  # None: we don't know
    city: str

    @property
    def occasions(self) -> tuple[Occasion, ...]:
        """What to go by, the most telling first. Most days the weather is nothing special."""
        special = () if self.weather in (None, "mild") else (self.weather,)
        return (*special, self.time)


def time_of(now: datetime) -> Time:
    hour = now.astimezone(rules.INDIA).hour
    return next((name for start, name in reversed(_STARTS) if hour >= start), "night")


def next_time(now: datetime) -> datetime:
    """When the next part of the day starts."""
    here = now.astimezone(rules.INDIA)
    midnight = here.replace(hour=0, minute=0, second=0, microsecond=0)
    starts = [midnight + timedelta(hours=hour) for hour, _ in _STARTS]
    return next((at for at in starts if at > here), starts[0] + timedelta(days=1))


def weather_of(code: int, rain_mm: float, feels: float) -> Weather:
    """In one word. "It's raining" has to be true, so a code for rain needs rain with it."""
    if code in _RAIN and rain_mm > 0:
        return "rainy"
    return "hot" if feels >= HOT else "cold" if feels <= COLD else "mild"


def suits(name: str, occasion: Occasion) -> bool:
    """Whether the dish of this name goes with it."""
    return rules.dish_kind(name) in _KINDS[occasion]


def how_well(name: str, occasions: Iterable[Occasion]) -> int:
    """0 if it doesn't go with the first of them, which is the reason we give. One that also goes
    with the others comes before the rest: a vada, for breakfast in the rain."""
    first, *others = occasions
    return 1 + sum(suits(name, each) for each in others) if suits(name, first) else 0


def to_look_for(occasion: Occasion, cuisines: Iterable[str]) -> list[str]:
    """The kinds of dishes that go with it, of cuisines that are there: one of each in turn."""
    there = [kinds for cuisine, kinds in SUITS[occasion].items() if cuisine in set(cuisines)]
    longest = max(map(len, there), default=0)
    return [kinds[turn] for turn in range(longest) for kinds in there if turn < len(kinds)]


def title(occasion: Occasion, city: str) -> str:
    return _TITLES[occasion].format(city=city)


def why(occasion: Occasion, city: str, asked: bool = False) -> str:
    return (_ASKED if asked else _NOW)[occasion].format(city=city)


def row[DishT](
    dishes: Iterable[DishT], moment: Moment, name: Callable[[DishT], str], rank: Callable
) -> tuple[Occasion | None, list[DishT]]:
    """For the start screen: the best dish of each kind that suits the moment, and what it suits.
    Nothing if that can't fill the row. `rank`: what counts more than the moment, lower first, and
    what decides after it."""
    dishes, all_of_it = list(dishes), moment.occasions
    for number, occasion in enumerate(all_of_it):
        order = all_of_it[number:]
        best: dict[str, DishT] = {}

        def key(dish: DishT, order=order) -> tuple:
            before, after = rank(dish)
            return (before, -how_well(name(dish), order), after)

        for dish in sorted((d for d in dishes if suits(name(d), occasion)), key=key):
            best.setdefault(rules.dish_kind(name(dish)), dish)
        if len(best) >= ENOUGH:
            return occasion, list(best.values())[:MOST]
    return None, []
