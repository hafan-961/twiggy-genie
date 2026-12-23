"""Search and menus. Filtering happens in Python so there is one copy of the rules.

A city has about 20 restaurants and 500 dishes, so loading them is cheap.
"""

import re
from collections.abc import Iterable
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import geo, rules
from app.core.errors import AppError
from app.core.schemas import (
    DishOut,
    MenuResult,
    RestaurantHit,
    RestaurantInfo,
    SearchFilters,
    SearchResult,
)
from app.db.models import Cart, Dish, Restaurant, User

DISHES_PER_HIT = 3
SPICY = 4  # out of 5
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


def _matches_query(query: str, dish: Dish, restaurant: Restaurant) -> bool:
    words = query.lower().split()
    # A restaurant is matched by two or more words of its name, on word boundaries,
    # so "Spice House 7" does not match "Spice House 64".
    phrase = rf"\b{re.escape(' '.join(words))}\b"
    if len(words) > 1 and re.search(phrase, restaurant.name.lower()):
        return True
    text = _search_text(dish, restaurant)
    return all(_singular(word) in text for word in words if word not in FILLER)


def _matches(filters: SearchFilters, restaurant: Restaurant, dish: Dish, eta: int) -> bool:
    return (
        (filters.query is None or _matches_query(filters.query, dish, restaurant))
        and (not filters.veg_only or dish.veg_type == "veg")
        and (filters.max_price is None or dish.price <= filters.max_price)
        and (filters.max_eta_minutes is None or eta <= filters.max_eta_minutes)
        and (filters.min_spice is None or dish.spice_level >= filters.min_spice)
        and (filters.max_spice is None or dish.spice_level <= filters.max_spice)
    )


def _empty_note(
    filters: SearchFilters, city: str, in_city: list[Restaurant], open_ids: set[str]
) -> str:
    if filters.query:
        for restaurant in in_city:
            named = restaurant.name.lower() == filters.query.strip().lower()
            if named and restaurant.id not in open_ids:
                return f"{restaurant.name} is closed right now."
    cuisines = sorted({r.cuisine for r in in_city if r.id in open_ids})
    if filters.cuisine and not any(_same_word(c, filters.cuisine) for c in cuisines):
        return f"No open {filters.cuisine} restaurant in {city}. There is: {', '.join(cuisines)}."
    return f"Nothing in {city} matches your diet, allergies and these filters."


async def search(
    session: AsyncSession,
    diner: rules.Diner,
    filters: SearchFilters,
    *,
    enforce_hours: bool = False,
    now: datetime | None = None,
) -> SearchResult:
    in_city = list(
        await session.scalars(
            select(Restaurant)
            .where(Restaurant.city == diner.city)
            .options(selectinload(Restaurant.dishes))
            .order_by(Restaurant.id)
        )
    )
    open_ids = {
        r.id for r in in_city if rules.is_taking_orders(r, enforce_hours=enforce_hours, now=now)
    }
    hits: list[RestaurantHit] = []
    for restaurant in in_city:
        if restaurant.id not in open_ids:
            continue
        if filters.cuisine and not _same_word(restaurant.cuisine, filters.cuisine):
            continue
        if filters.min_rating is not None and restaurant.rating < filters.min_rating:
            continue
        km = geo.distance_km(diner.lat, diner.lng, restaurant.lat, restaurant.lng)
        matching = [
            _dish(dish, eta)
            for dish in restaurant.dishes
            if not rules.food_block_reason(diner, dish)
            and _matches(filters, restaurant, dish, eta := geo.eta_minutes(dish.prep_minutes, km))
        ]
        if not matching:
            continue
        matching.sort(key=lambda d: (-d.rating, d.price, d.id))
        # The data repeats dish names within a restaurant; show each name once.
        distinct = list({d.name: d for d in reversed(matching)}.values())[::-1]
        hits.append(
            RestaurantHit(
                **_info(restaurant, True).model_dump(),
                eta_minutes=min(d.eta_minutes for d in matching),
                matching_dishes=distinct[:DISHES_PER_HIT],
            )
        )
    hits.sort(key=lambda h: (-h.rating, h.eta_minutes, h.id))
    return SearchResult(
        restaurants=hits[: filters.limit],
        note=None if hits else _empty_note(filters, diner.city, in_city, open_ids),
        warnings=diner.allergens.warnings,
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
