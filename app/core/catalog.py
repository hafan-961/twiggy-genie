"""Search and menus. Filtering happens in Python so there is one copy of the rules.

A city has about 20 restaurants and 500 dishes, so loading them is cheap.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import chain

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import geo, rules
from app.core.errors import AppError
from app.core.schemas import (
    DishOut,
    MenuResult,
    NoMatch,
    RestaurantHit,
    RestaurantInfo,
    SearchFilters,
    SearchResult,
    Suggestion,
)
from app.db.models import Cart, Dish, Restaurant, User

DISHES_PER_HIT = 3
SUGGESTIONS = 5
SPICY = 4  # out of 5
SWEET = (["sweet"], ["mithai"])  # as a whole search, these mean desserts
# Words about the meal, not the dish: "jain food" is a search for "jain".
FILLER = {"food", "dish", "dishes", "meal", "breakfast", "lunch", "dinner"}


def diner_for(user: User, extra_allergens: Iterable[str] = ()) -> rules.Diner:
    """Profile allergies plus extras. Extras can only add restrictions."""
    return rules.Diner(
        diet=user.diet,
        allergens=rules.parse_allergens([*user.allergens, *extra_allergens]),
        city=user.city,
        lat=user.lat,
        lng=user.lng,
    )


async def load_diner(
    session: AsyncSession, user_id: int, extra_allergens: Iterable[str] = ()
) -> rules.Diner:
    """The user's limits, including allergies added to their cart."""
    user = await session.get_one(User, user_id)
    in_cart = await session.scalar(select(Cart.extra_allergens).where(Cart.user_id == user_id))
    return diner_for(user, [*(in_cart or []), *extra_allergens])


async def city_centre(session: AsyncSession, city: str) -> tuple[float, float]:
    """Default delivery address: the middle of the city's restaurants."""
    lat, lng = (
        await session.execute(
            select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(
                Restaurant.city == city
            )
        )
    ).one()
    if lat is None:
        raise AppError("UNKNOWN_CITY", f"We have no restaurants in {city}.")
    return float(lat), float(lng)


def _info(restaurant: Restaurant, taking_orders: bool) -> RestaurantInfo:
    return RestaurantInfo(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=taking_orders,
        price_band=restaurant.price_band,
    )


def _dish(dish: Dish, eta: int | None) -> DishOut:
    return DishOut(
        id=dish.id,
        name=dish.name,
        price=dish.price,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        rating=dish.rating,
        prep_minutes=dish.prep_minutes,
        eta_minutes=eta,
    )


def _same_word(a: str, b: str) -> bool:
    return a.strip().lower().rstrip("s") == b.strip().lower().rstrip("s")


def _singular(word: str) -> str:
    """So that "biryanis" finds a biryani."""
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def _search_text(dish: Dish, restaurant: Restaurant) -> str:
    """What a query is matched against: names, plus the labels people search by."""
    labels = {
        "vegetarian": rules.diet_allows("veg", dish.veg_type, dish.jain_friendly),
        "jain": rules.diet_allows("jain", dish.veg_type, dish.jain_friendly),
        "spicy": dish.spice_level >= SPICY,
    }
    words = [dish.name, restaurant.cuisine, *(label for label, true in labels.items() if true)]
    return " ".join(words).lower()


def _names_place(query: str, restaurant: Restaurant) -> bool:
    """Two or more words of a restaurant's name, on word boundaries, so that "Spice House 7" does
    not match "Spice House 64"."""
    words = query.lower().split()
    phrase = rf"\b{re.escape(' '.join(words))}\b"
    return len(words) > 1 and bool(re.search(phrase, restaurant.name.lower()))


def _matches_query(query: str, dish: Dish, restaurant: Restaurant) -> bool:
    if _names_place(query, restaurant):
        return True
    words, text = query.lower().split(), _search_text(dish, restaurant)
    return all(_singular(word) in text for word in words if word not in FILLER)


@dataclass(frozen=True)
class _Option:
    """A dish that can be delivered to the diner now, whether or not it suits them."""

    dish: Dish
    restaurant: Restaurant
    eta: int


def _is_named(filters: SearchFilters, option: _Option) -> bool:
    """Is it the dish, restaurant or cuisine that was asked for?"""
    if filters.cuisine and not _same_word(option.restaurant.cuisine, filters.cuisine):
        return False
    return not filters.query or _matches_query(filters.query, option.dish, option.restaurant)


def _is_within_limits(filters: SearchFilters, option: _Option) -> bool:
    dish = option.dish
    return (
        (not filters.veg_only or rules.diet_allows("veg", dish.veg_type, dish.jain_friendly))
        and (not filters.jain_only or rules.diet_allows("jain", dish.veg_type, dish.jain_friendly))
        and (filters.max_price is None or dish.price <= filters.max_price)
        and (filters.max_eta_minutes is None or option.eta <= filters.max_eta_minutes)
    )


def _is_to_taste(filters: SearchFilters, option: _Option) -> bool:
    spice = option.dish.spice_level
    return (
        (filters.min_spice is None or spice >= filters.min_spice)
        and (filters.max_spice is None or spice <= filters.max_spice)
        and (filters.min_rating is None or option.restaurant.rating >= filters.min_rating)
    )


def _by_restaurant(options: list[_Option]) -> list[RestaurantHit]:
    grouped: dict[str, list[_Option]] = defaultdict(list)
    for option in options:
        grouped[option.restaurant.id].append(option)
    hits = []
    for group in grouped.values():
        dishes = sorted(
            (_dish(o.dish, o.eta) for o in group), key=lambda d: (-d.rating, d.price, d.id)
        )
        # The data repeats dish names within a restaurant; show each name once.
        distinct = list({d.name: d for d in reversed(dishes)}.values())[::-1]
        hits.append(
            RestaurantHit(
                **_info(group[0].restaurant, True).model_dump(),
                eta_minutes=min(o.eta for o in group),
                matching_dishes=distinct[:DISHES_PER_HIT],
            )
        )
    return sorted(hits, key=lambda h: (-h.rating, h.eta_minutes, h.id))


# --- when nothing matches: why, and what else there is ---


def _what(filters: SearchFilters) -> str:
    """What was asked for, in words."""
    if filters.query:
        return filters.query.strip()
    cuisine = filters.cuisine or ""
    if _same_word(cuisine, "Desserts"):
        return "dessert"
    if cuisine.lower().endswith("food"):
        return cuisine.lower()
    return f"{cuisine} food" if cuisine else "dish"


def _ruled_out(diner: rules.Diner, options: list[_Option]) -> str | None:
    """Why the diner can't have any of these, or None if they can have one."""
    diet = rules.DIET_NAMES[diner.diet]
    off_diet = [
        not rules.diet_allows(diner.diet, o.dish.veg_type, o.dish.jain_friendly) for o in options
    ]
    unsafe = [rules.allergen_hits(diner.allergens, o.dish.name, o.dish.allergens) for o in options]
    if all(off_diet):
        return f"it doesn't fit your {diet} diet"
    if all(unsafe):
        return f"it isn't safe for you: it has {', '.join(sorted(set(chain(*unsafe))))}"
    if all(off or hits for off, hits in zip(off_diet, unsafe, strict=True)):
        avoided = ", ".join([*sorted(diner.allergens.tags), *sorted(diner.allergens.name_terms)])
        return f"it doesn't suit your {diet} diet and your allergies ({avoided})"
    return None


def _query_words(filters: SearchFilters) -> list[str]:
    words = (filters.query or "").lower().split()
    return [_singular(word) for word in words if word not in FILLER]


def _why_nothing(
    filters: SearchFilters, diner: rules.Diner, closed: list[Restaurant], options: list[_Option]
) -> tuple[NoMatch, str]:
    asked, city = (filters.query or "").strip(), diner.city
    for restaurant in closed:
        if restaurant.name.lower() == asked.lower():
            return "closed", f"{restaurant.name} is closed right now."

    what = _what(filters)
    if named := [o for o in options if _is_named(filters, o)]:
        place = asked and any(_names_place(asked, o.restaurant) for o in named)
        if reason := _ruled_out(diner, named):
            there = (
                f"Nothing at {what} is right for you:" if place else f"There is {what} here, but"
            )
            return "unsuitable", f"{there} {reason}."
        spicy = "" if filters.min_spice is None else "spicy "
        mild = "" if filters.max_spice is None else "mild "
        limits = [
            f" under Rs {filters.max_price}" if filters.max_price else "",
            f" within {filters.max_eta_minutes} minutes" if filters.max_eta_minutes else "",
        ]
        dish = f"{spicy or mild}dish at {what}" if place else f"{spicy or mild}{what}"
        return "limits", f"No {dish}{''.join(limits)} suits you{'' if place else ' here'}."

    cuisines = sorted({o.restaurant.cuisine for o in options})
    if filters.cuisine and not any(_same_word(c, filters.cuisine) for c in cuisines):
        kind = "dessert" if _same_word(filters.cuisine, "Desserts") else filters.cuisine
        only = f"only {', '.join(cuisines)}" if cuisines else "nor any other"
        return "unavailable", f"There's no {kind} restaurant open in {city}, {only}."
    note = f"There's no {what} at any open restaurant in {city}."
    # Nobody sells "chicken 65", but the real obstacle is that this diner can't have chicken.
    for word in _query_words(filters):
        alike = [o for o in options if word in o.dish.name.lower()]
        if alike and (reason := _ruled_out(diner, alike)):
            note += f" There is other {word} here, but {reason}."
            break
    return "unavailable", note


def _closest(
    filters: SearchFilters, safe: list[_Option], options: list[_Option]
) -> list[Suggestion]:
    """Dishes the diner can have within their limits, the most like what they asked for first."""
    words = _query_words(filters)

    def shared(option: _Option) -> int:
        return sum(word in option.dish.name.lower() for word in words)

    alike: list[_Option] = []
    if filters.query or filters.cuisine:
        alike = [o for o in options if _is_named(filters, o)] or [o for o in options if shared(o)]
    cuisines = {o.restaurant.cuisine for o in alike}
    light = _same_word(filters.cuisine or "", "Healthy")
    hottest = 0 if light else (5 if filters.max_spice is None else filters.max_spice)

    def is_similar(option: _Option) -> bool:
        return bool(shared(option)) or option.restaurant.cuisine in cuisines

    def distance(option: _Option):
        spice, cuisine = option.dish.spice_level, option.restaurant.cuisine
        return (
            -shared(option),
            not is_similar(option),
            cuisine == "Desserts",  # unless they asked for one, it isn't a meal
            max((filters.min_spice or 0) - spice, spice - hottest, 0),
            -option.dish.rating,
            option.eta,
            option.dish.id,
        )

    best: dict[str, _Option] = {}
    for option in sorted((o for o in safe if _is_within_limits(filters, o)), key=distance):
        best.setdefault(rules.dish_kind(option.dish.name), option)
    return [
        Suggestion(
            **_dish(o.dish, o.eta).model_dump(),
            restaurant_id=o.restaurant.id,
            restaurant_name=o.restaurant.name,
            similar=is_similar(o),
        )
        for o in list(best.values())[:SUGGESTIONS]
    ]


async def search(
    session: AsyncSession,
    diner: rules.Diner,
    filters: SearchFilters,
    *,
    enforce_hours: bool = False,
    now: datetime | None = None,
) -> SearchResult:
    if _query_words(filters) in SWEET:
        filters = filters.model_copy(update={"query": "dessert"})
    in_city = list(
        await session.scalars(
            select(Restaurant)
            .where(Restaurant.city == diner.city)
            .options(selectinload(Restaurant.dishes))
            .order_by(Restaurant.id)
        )
    )
    closed, options = [], []
    for restaurant in in_city:
        if not rules.is_taking_orders(restaurant, enforce_hours=enforce_hours, now=now):
            closed.append(restaurant)
            continue
        km = geo.distance_km(diner.lat, diner.lng, restaurant.lat, restaurant.lng)
        options += [
            _Option(dish, restaurant, geo.eta_minutes(dish.prep_minutes, km))
            for dish in restaurant.dishes
        ]
    safe = [o for o in options if not rules.food_block_reason(diner, o.dish)]
    checks = (_is_named, _is_within_limits, _is_to_taste)
    found = [o for o in safe if all(check(filters, o) for check in checks)]
    warnings = diner.allergens.warnings
    if found:
        return SearchResult(restaurants=_by_restaurant(found)[: filters.limit], warnings=warnings)
    reason, note = _why_nothing(filters, diner, closed, options)
    return SearchResult(
        restaurants=[],
        reason=reason,
        note=note,
        instead=_closest(filters, safe, options),
        warnings=warnings,
    )


async def get_menu(
    session: AsyncSession,
    diner: rules.Diner,
    restaurant_id: str,
    *,
    enforce_hours: bool = False,
    now: datetime | None = None,
) -> MenuResult:
    # A query (not session.get) so dishes load even if the restaurant is already in the session.
    restaurant = await session.scalar(
        select(Restaurant)
        .where(Restaurant.id == restaurant_id.strip().upper())
        .options(selectinload(Restaurant.dishes))
    )
    if restaurant is None:
        raise AppError("NOT_FOUND", "No restaurant with that id. Use search_restaurants.")

    taking_orders = rules.is_taking_orders(restaurant, enforce_hours=enforce_hours, now=now)
    local = restaurant.city == diner.city
    km = geo.distance_km(diner.lat, diner.lng, restaurant.lat, restaurant.lng)
    safe = [d for d in restaurant.dishes if not rules.food_block_reason(diner, d)]
    return MenuResult(
        restaurant=_info(restaurant, taking_orders),
        deliverable=taking_orders and local,
        dishes=[
            _dish(d, geo.eta_minutes(d.prep_minutes, km) if taking_orders and local else None)
            for d in safe
        ],
        hidden_count=len(restaurant.dishes) - len(safe),
        warnings=diner.allergens.warnings,
    )
