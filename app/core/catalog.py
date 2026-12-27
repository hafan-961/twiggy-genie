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

from app.core import geo, likeness, rules
from app.core.errors import AppError
from app.core.schemas import (
    ClosedPlace,
    DishAtPlace,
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
CLOSED_SHOWN = 8
SWEET = (["sweet"], ["mithai"], ["dessert"])  # as a whole search, these mean desserts
# Words about the meal, not the dish: "jain food" is a search for "jain".
FILLER = {"food", "dish", "dishes", "meal", "breakfast", "lunch", "dinner"}
JOINED = 7  # letters. "Butterchicken" is two words, but there is no egg in a "Veg Gravy"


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


def _closes_at(restaurant: Restaurant, enforce_hours: bool, now: datetime) -> datetime | None:
    return rules.next_change(restaurant.open_hours, now) if enforce_hours else None


def _closed_places(
    filters: SearchFilters,
    diner: rules.Diner,
    closed: list[Restaurant],
    enforce_hours: bool,
    now: datetime,
) -> list[ClosedPlace]:
    """Closed restaurants that have something for this diner, to show as closed."""
    places = []
    for restaurant in sorted(closed, key=lambda r: (-r.rating, r.id)):
        if filters.cuisine and not _same_word(restaurant.cuisine, filters.cuisine):
            continue
        suits = (d for d in restaurant.dishes if not rules.food_block_reason(diner, d))
        if not (dish := next(suits, None)):
            continue
        # A restaurant switched off altogether has no time to open at.
        opens = enforce_hours and restaurant.is_open
        places.append(
            ClosedPlace(
                id=restaurant.id,
                name=restaurant.name,
                cuisine=restaurant.cuisine,
                rating=restaurant.rating,
                dish=dish.name,
                opens_at=rules.next_change(restaurant.open_hours, now) if opens else None,
            )
        )
    return places[:CLOSED_SHOWN]


def _dish(
    dish: Dish, restaurant: Restaurant, km: float, eta: int | None, closes_at: datetime | None
) -> DishOut:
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
        cuisine=restaurant.cuisine,
        city=restaurant.city,
        distance_km=round(km, 1),
        closes_at=closes_at,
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
        "spicy": dish.spice_level >= rules.SPICY,
    }
    words = [dish.name, restaurant.cuisine, *(label for label, true in labels.items() if true)]
    return " ".join(words).lower()


def _names_place(query: str, restaurant: Restaurant) -> bool:
    """Two or more words of a restaurant's name, on word boundaries, so that "Spice House 7" does
    not match "Spice House 64"."""
    words = query.lower().split()
    phrase = rf"\b{re.escape(' '.join(words))}\b"
    return len(words) > 1 and bool(re.search(phrase, restaurant.name.lower()))


def _has(text: str, word: str) -> bool:
    """Part of a word will do, but not part of a number: "Dosa Junction 7" isn't number 97."""
    if word.isdigit():
        return bool(re.search(rf"\b{word}\b", text))
    word = _singular(word)
    return word in text or len(word) >= JOINED and word in text.replace(" ", "")


def _matches_query(query: str, dish: Dish, restaurant: Restaurant) -> bool:
    if _names_place(query, restaurant):
        return True
    place = restaurant.name.lower()
    if place in query.lower():  # "Royal Co 19 noodles", "a dosa from Dosa Co 25"
        query = re.sub(rf"(?:\b(?:from|at|of) )?\b{re.escape(place)}\b", " ", query.lower())
    text = _search_text(dish, restaurant)
    return all(_has(text, word) for word in query.lower().split() if word not in FILLER)


@dataclass(frozen=True)
class _Option:
    """A dish that can be delivered to the diner now, whether or not it suits them."""

    dish: Dish
    restaurant: Restaurant
    km: float
    eta: int
    closes_at: datetime | None


def _is_named(filters: SearchFilters, option: _Option) -> bool:
    """Is it the dish, restaurant or cuisine that was asked for?"""
    if filters.cuisine and not _same_word(option.restaurant.cuisine, filters.cuisine):
        return False
    return not filters.query or _matches_query(filters.query, option.dish, option.restaurant)


def _is_right_diet(filters: SearchFilters, option: _Option) -> bool:
    """The diet asked for in this search. The diner's own is checked separately."""
    dish = option.dish
    return not (
        (filters.veg_only and not rules.diet_allows("veg", dish.veg_type, dish.jain_friendly))
        or (filters.jain_only and not rules.diet_allows("jain", dish.veg_type, dish.jain_friendly))
        # Whoever eats non-veg may eat the rest too, but this is what they asked to see.
        or (filters.nonveg_only and dish.veg_type != "nonveg")
    )


def _read_nonveg(filters: SearchFilters) -> SearchFilters:
    """ "Non-veg biryani" is a biryani among the non-veg dishes. The MCP tool has no setting for
    this, so its query has to do. Some assistants also take it for a cuisine."""
    query, in_query = rules.split_nonveg(filters.query or "")
    cuisine, in_cuisine = rules.split_nonveg(filters.cuisine or "")
    if not (in_query or in_cuisine):
        return filters
    found = {"query": query or None, "cuisine": cuisine or None, "nonveg_only": True}
    return filters.model_copy(update=found)


def _excess(filters: SearchFilters, option: _Option) -> float:
    """How far it is over the price and time asked for. 0 if it is within both."""
    price, minutes = filters.max_price, filters.max_eta_minutes
    return max(option.dish.price / price - 1 if price else 0, 0) + max(
        option.eta / minutes - 1 if minutes else 0, 0
    )


def _is_within_limits(filters: SearchFilters, option: _Option) -> bool:
    return not _excess(filters, option)


def _is_to_taste(filters: SearchFilters, option: _Option) -> bool:
    spice = option.dish.spice_level
    return (
        (filters.min_spice is None or spice >= filters.min_spice)
        and (filters.max_spice is None or spice <= filters.max_spice)
        and (filters.min_rating is None or option.restaurant.rating >= filters.min_rating)
    )


def _is_as_asked(filters: SearchFilters, option: _Option) -> bool:
    """Apart from the name: the diet, the limits and how spicy it should be."""
    checks = (_is_right_diet, _is_within_limits, _is_to_taste)
    return all(check(filters, option) for check in checks)


def _by_restaurant(options: list[_Option], words: list[str]) -> list[RestaurantHit]:
    """`words` are what they searched for. "Biryani" is also a cuisine, and such a restaurant sells
    other dishes too, so what is called that comes first."""

    def is_called_that(dish: DishOut) -> bool:
        return all(_has(dish.name.lower(), word) for word in words)

    grouped: dict[str, list[_Option]] = defaultdict(list)
    for option in options:
        grouped[option.restaurant.id].append(option)
    hits = []
    for group in grouped.values():
        dishes = sorted(
            (_dish(o.dish, o.restaurant, o.km, o.eta, o.closes_at) for o in group),
            key=lambda d: (-d.rating, d.price, d.id),
        )
        # The data repeats dish names within a restaurant; show each name once, at its best price.
        cheapest: dict[str, DishOut] = {}
        for dish in dishes:
            if dish.name not in cheapest or dish.price < cheapest[dish.name].price:
                cheapest[dish.name] = dish
        distinct = [dish for dish in dishes if cheapest[dish.name] is dish]
        # Different dishes first, so that three sizes of one don't hide the others.
        kinds = [rules.dish_kind(d.name) for d in distinct]
        size = [kinds[:i].count(kind) for i, kind in enumerate(kinds)]
        rank = [(not is_called_that(dish), n) for dish, n in zip(distinct, size, strict=True)]
        varied = [distinct[i] for i in sorted(range(len(distinct)), key=rank.__getitem__)]
        hits.append(
            RestaurantHit(
                **_info(group[0].restaurant, True).model_dump(),
                eta_minutes=min(o.eta for o in group),
                matching_dishes=varied[:DISHES_PER_HIT],
            )
        )

    def order(hit: RestaurantHit) -> tuple:
        return (not is_called_that(hit.matching_dishes[0]), -hit.rating, hit.eta_minutes, hit.id)

    return sorted(hits, key=order)


# --- when nothing matches: why, and what else there is ---


def _what(filters: SearchFilters) -> str:
    """The dish or kind of food that was asked for, in words."""
    if filters.query:
        return filters.query.strip()
    cuisine = filters.cuisine or ""
    if _same_word(cuisine, "Desserts"):
        return "dessert"
    if cuisine.lower().endswith("food"):
        return cuisine.lower()
    return f"{cuisine} food" if cuisine else "food"


def _described(filters: SearchFilters, place: bool) -> str:
    """All that was asked for: "spicy Chinese food under Rs 300 here"."""
    spice = "spicy" if filters.min_spice else "" if filters.max_spice is None else "mild"
    words = [
        spice,
        "Jain" if filters.jain_only else "vegetarian" if filters.veg_only else "",
        "non-veg" if filters.nonveg_only else "",
        f"food at {_what(filters)}" if place else _what(filters),
        f"under Rs {filters.max_price}" if filters.max_price else "",
        f"within {filters.max_eta_minutes} minutes" if filters.max_eta_minutes else "",
        f"from a restaurant rated {filters.min_rating:g} or more" if filters.min_rating else "",
        "" if place else "here",
    ]
    return " ".join(word for word in words if word)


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


def _at_closed(filters: SearchFilters, closed: list[Restaurant]) -> list[_Option]:
    """What the closed restaurants would have of it."""
    options = (_Option(dish, place, 0, 0, None) for place in closed for dish in place.dishes)
    return [option for option in options if _is_named(filters, option)]


def _opens_first(options: list[_Option], now: datetime, has_it: str) -> str:
    """ "Grill Co 43 has it, and opens at 10 am." If it's switched off, we can't say when."""
    places = [option.restaurant for option in options if option.restaurant.is_open]
    if not places:
        return ""
    opens, _, name = min((rules.next_change(r.open_hours, now), -r.rating, r.name) for r in places)
    return f" {name} {has_it}, and opens at {rules.clock(opens)}."


def _why_nothing(
    filters: SearchFilters,
    diner: rules.Diner,
    closed: list[Restaurant],
    options: list[_Option],
    enforce_hours: bool,
    now: datetime,
) -> tuple[NoMatch, str]:
    asked, city = (filters.query or "").strip(), diner.city

    def is_closed(restaurant: Restaurant) -> tuple[NoMatch, str]:
        how = rules.how_closed(restaurant, enforce_hours=enforce_hours, now=now)
        return "closed", f"{how}."

    for restaurant in closed:
        if restaurant.name.lower() == asked.lower():
            return is_closed(restaurant)
    if not options:
        note = f"No restaurant in {city} is open right now."
        opening = [rules.next_change(r.open_hours, now) for r in closed if r.is_open]
        if enforce_hours and opening:
            note += f" The first one opens at {rules.clock(min(opening))}."
        return "closed", note

    if named := [o for o in options if _is_named(filters, o)]:
        place = bool(asked) and any(_names_place(asked, o.restaurant) for o in named)
        if reason := _ruled_out(diner, named):
            anything = SearchFilters(query=filters.query, cuisine=filters.cuisine)
            return "unsuitable", f"There is {_described(anything, place)}, but {reason}."
        what = _described(filters, place)
        if fitting := [o for o in named if _is_as_asked(filters, o)]:
            return "limits", f"There is {what}, but {_ruled_out(diner, fitting)}."
        return "limits", f"There's no {what}."

    for restaurant in closed:
        if _names_place(asked, restaurant):  # "Grill Co", for "Grill Co 43"
            return is_closed(restaurant)

    cuisines = {o.restaurant.cuisine for o in options}
    no_such_place = filters.cuisine and not any(_same_word(c, filters.cuisine) for c in cuisines)
    later = _at_closed(SearchFilters(cuisine=filters.cuisine) if no_such_place else filters, closed)
    # "No open restaurant" sounds as if a closed one had it. So only say that if it's true.
    open_ = "open " if later else ""
    fitting = [o for o in _safe(diner, later) if _is_as_asked(filters, o)]
    if no_such_place:
        kind = "dessert" if _same_word(filters.cuisine, "Desserts") else filters.cuisine
        cuisines |= set() if later else {restaurant.cuisine for restaurant in closed}
        only = ", ".join(sorted(cuisines))
        note = f"There's no {kind} restaurant {open_}in {city}, only {only}."
        return "unavailable", note + _opens_first(fitting, now, "is one")
    note = f"There's no {_what(filters)} at any {open_}restaurant in {city}."
    note += _opens_first(fitting, now, "has it")
    # Nobody sells "chicken 65", but the real obstacle is that this diner can't have chicken.
    for word in _query_words(filters):
        alike = [o for o in options if _has(o.dish.name.lower(), word)]
        if alike and (reason := _ruled_out(diner, alike)):
            note += f" There is other {word} here, but {reason}."
            break
    return "unavailable", note


def _closest(
    filters: SearchFilters, safe: list[_Option], options: list[_Option]
) -> list[Suggestion]:
    """Dishes the diner can have within their limits, the most like what they asked for first.
    If there are none, those just over the limits, marked as such."""
    words = _query_words(filters)

    def shared(option: _Option) -> int:
        name = option.dish.name.lower()  # but there is no "ice" cream in "rice"
        starts = [word for word in words if re.search(rf"\b{re.escape(word)}", name)]
        return len(starts) or sum(len(word) >= JOINED and _has(name, word) for word in words)

    alike: list[_Option] = []
    if filters.query or filters.cuisine:
        alike = [o for o in options if _is_named(filters, o)] or [o for o in options if shared(o)]
    cuisines = {o.restaurant.cuisine for o in alike}
    if not alike and (kind := likeness.kind_of(filters.query or "")):
        cuisines = {kind}  # nobody sells jalebi, so other sweets come closest
    light = _same_word(filters.cuisine or "", "Healthy")
    hottest = 0 if light else (5 if filters.max_spice is None else filters.max_spice)

    def is_similar(option: _Option) -> bool:
        return bool(shared(option)) or option.restaurant.cuisine in cuisines

    def distance(option: _Option):
        spice, cuisine = option.dish.spice_level, option.restaurant.cuisine
        return (
            -shared(option),
            not is_similar(option),
            _excess(filters, option),
            cuisine == "Desserts",  # unless they asked for one, it isn't a meal
            max((filters.min_spice or 0) - spice, spice - hottest, 0),
            -option.dish.rating,
            option.eta,
            option.dish.id,
        )

    right_diet = [o for o in safe if _is_right_diet(filters, o)]
    if filters.nonveg_only and not right_diet:  # they can't have any, so offer what they can
        right_diet = safe
    within = [o for o in right_diet if _is_within_limits(filters, o)]
    best: dict[str, _Option] = {}
    for option in sorted(within or right_diet, key=distance):
        best.setdefault(rules.dish_kind(option.dish.name), option)
    return [
        Suggestion(**_at_place(o).model_dump(), similar=is_similar(o), over_limit=not within)
        for o in list(best.values())[:SUGGESTIONS]
    ]


async def _in_city(
    session: AsyncSession, diner: rules.Diner, enforce_hours: bool, now: datetime
) -> tuple[list[Restaurant], list[_Option]]:
    """The diner's city: its closed restaurants, and every dish of the open ones."""
    in_city = await session.scalars(
        select(Restaurant)
        .where(Restaurant.city == diner.city)
        .options(selectinload(Restaurant.dishes))
        .order_by(Restaurant.id)
    )
    closed: list[Restaurant] = []
    options: list[_Option] = []
    for restaurant in in_city:
        if not rules.is_taking_orders(restaurant, enforce_hours=enforce_hours, now=now):
            closed.append(restaurant)
            continue
        km = geo.distance_km(diner.lat, diner.lng, restaurant.lat, restaurant.lng)
        closes_at = _closes_at(restaurant, enforce_hours, now)
        options += [
            _Option(dish, restaurant, km, geo.eta_minutes(dish.prep_minutes, km), closes_at)
            for dish in restaurant.dishes
        ]
    return closed, options


def _safe(diner: rules.Diner, options: list[_Option]) -> list[_Option]:
    return [o for o in options if not rules.food_block_reason(diner, o.dish)]


def _at_place(option: _Option) -> DishAtPlace:
    dish = _dish(option.dish, option.restaurant, option.km, option.eta, option.closes_at)
    return DishAtPlace(
        **dish.model_dump(),
        restaurant_id=option.restaurant.id,
        restaurant_name=option.restaurant.name,
    )


async def dishes(
    session: AsyncSession,
    diner: rules.Diner,
    *,
    enforce_hours: bool = False,
    now: datetime | None = None,
) -> list[DishAtPlace]:
    """Every dish the diner can have and order now, to browse and to compare."""
    _, options = await _in_city(session, diner, enforce_hours, now or datetime.now(rules.INDIA))
    return [_at_place(option) for option in _safe(diner, options)]


def _spelled_right(
    filters: SearchFilters, options: list[_Option], closed: list[Restaurant]
) -> tuple[SearchFilters, str | None]:
    """ "Rasamalai" is what someone else writes as "Rasmalai". Only if nothing has the name as it is
    written. Also says so, in words."""
    query = (filters.query or "").strip()
    places = [*{o.restaurant.id: o.restaurant for o in options}.values(), *closed]
    dishes = [dish for place in places for dish in place.dishes]
    asked = SearchFilters(query=query)
    if not query or any(_is_named(asked, o) for o in options) or _at_closed(asked, closed):
        return filters, None
    right = likeness.spelled_right(query, (rules.dish_kind(dish.name) for dish in dishes))
    fixed = SearchFilters(query=right)
    if not right or not any(_is_named(fixed, o) for o in [*options, *_at_closed(fixed, closed)]):
        return filters, None
    return filters.model_copy(update={"query": right}), f"This is for {right}, not {query}."


async def search(
    session: AsyncSession,
    diner: rules.Diner,
    filters: SearchFilters,
    *,
    enforce_hours: bool = False,
    now: datetime | None = None,
) -> SearchResult:
    filters = _read_nonveg(filters)
    if _query_words(filters) in SWEET:
        filters = filters.model_copy(update={"query": "dessert"})
    now = now or datetime.now(rules.INDIA)
    closed, options = await _in_city(session, diner, enforce_hours, now)
    filters, spelling = _spelled_right(filters, options, closed)
    safe = _safe(diner, options)
    found = [o for o in safe if _is_named(filters, o) and _is_as_asked(filters, o)]
    warnings = diner.allergens.warnings
    shut = _closed_places(filters, diner, closed, enforce_hours, now)
    if found:
        hits = _by_restaurant(found, _query_words(filters))[: filters.limit]
        return SearchResult(restaurants=hits, note=spelling, closed=shut, warnings=warnings)
    reason, note = _why_nothing(filters, diner, closed, options, enforce_hours, now)
    return SearchResult(
        restaurants=[],
        reason=reason,
        note=note,
        instead=_closest(filters, safe, options),
        closed=shut,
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
    now = now or datetime.now(rules.INDIA)
    closes_at = _closes_at(restaurant, enforce_hours, now) if taking_orders else None
    return MenuResult(
        restaurant=_info(restaurant, taking_orders),
        deliverable=taking_orders and local,
        dishes=[
            _dish(
                d,
                restaurant,
                km,
                geo.eta_minutes(d.prep_minutes, km) if taking_orders and local else None,
                closes_at,
            )
            for d in safe
        ],
        hidden_count=len(restaurant.dishes) - len(safe),
        warnings=diner.allergens.warnings,
    )
