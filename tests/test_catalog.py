"""Search and menus against the real dataset."""

import pytest
from sqlalchemy import select

from app.core import catalog, geo, rules
from app.core.errors import AppError
from app.core.schemas import SearchFilters
from app.db.models import Restaurant
from app.mcp_server.tools import CUISINES

ALL_TAGS = ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"]


async def diner(session, city="Bengaluru", diet="nonveg", allergens=()):
    lat, lng = await catalog.city_centre(session, city)
    return rules.Diner(diet, rules.parse_allergens(allergens), city, lat, lng)


async def search(session, person, **filters):
    return await catalog.search(session, person, SearchFilters(**filters))


def dishes(result):
    return [d for hit in result.restaurants for d in hit.matching_dishes]


@pytest.mark.parametrize("city", geo.CITIES)
async def test_search_stays_in_city_and_skips_closed(session, city):
    result = await search(session, await diner(session, city), limit=30)
    assert result.restaurants
    assert all(hit.city == city and hit.is_open for hit in result.restaurants)


async def test_strictest_diner_never_sees_a_blocked_dish(session):
    for city in geo.CITIES:
        person = await diner(session, city, "jain", ALL_TAGS)
        for dish in dishes(await search(session, person, limit=30)):
            assert dish.jain_friendly and dish.veg_type == "veg" and not dish.allergens
    for restaurant in await session.scalars(select(Restaurant)):
        menu = await catalog.get_menu(session, person, restaurant.id)
        assert all(d.jain_friendly and not d.allergens for d in menu.dishes)
        assert len(menu.dishes) + menu.hidden_count == 25


async def test_spicy_under_300_within_30_minutes_without_peanut(session):
    person = await diner(session, diet="veg", allergens=["peanut"])
    result = await search(session, person, min_spice=4, max_price=300, max_eta_minutes=30)
    assert dishes(result)
    for dish in dishes(result):
        assert dish.spice_level >= 4 and dish.price <= 300 and dish.eta_minutes <= 30
        assert dish.veg_type == "veg" and "peanut" not in dish.allergens


async def test_extra_allergens_only_add_restrictions(session):
    person = await diner(session, allergens=["peanut"])
    result = await search(session, person, limit=30)
    assert not any("peanut" in d.allergens for d in dishes(result))


async def test_each_dish_name_appears_once_per_restaurant(session):
    result = await search(session, await diner(session), limit=30)
    for hit in result.restaurants:
        names = [d.name for d in hit.matching_dishes]
        assert len(names) == len(set(names)) <= 3


@pytest.mark.parametrize("city", ["Delhi", "Pune"])
async def test_no_chinese_dish_is_soy_free(session, city):
    person = await diner(session, city, "veg", ["soy"])
    result = await search(session, person, cuisine="chinese")
    assert result.restaurants == []
    assert result.note == "There is chinese food here, but it isn't safe for you: it has soy."
    assert result.instead and all("soy" not in dish.allergens for dish in result.instead)


async def test_notes_explain_why_nothing_matched(session):
    result = await search(session, await diner(session, "Hyderabad"), cuisine="Chinese")
    assert result.note.startswith("There's no Chinese restaurant open in Hyderabad, only Biryani,")
    closed = await session.get(Restaurant, "R013")
    result = await search(session, await diner(session, closed.city), query=closed.name)
    assert result.note == f"{closed.name} is closed right now."
    # Some of it breaks the diet, and the rest has the allergen.
    person = await diner(session, "Chennai", "veg", ["tree_nut"])
    result = await search(session, person, cuisine="Biryani")
    assert result.reason == "unsuitable"
    assert result.note.endswith("doesn't suit your vegetarian diet and your allergies (tree_nut).")


async def test_what_is_offered_instead_keeps_every_hard_limit(session):
    person = await diner(session, "Bengaluru", "nonveg", ["shellfish"])
    limits = {"max_price": 300, "max_eta_minutes": 40, "jain_only": True}
    result = await search(session, person, query="butter chicken", **limits)
    assert result.restaurants == [] and result.instead
    for dish in result.instead:
        assert dish.jain_friendly and dish.price <= 300 and dish.eta_minutes <= 40
        assert "shellfish" not in dish.allergens
    kinds = [dish.name.split(" (")[0] for dish in result.instead]
    assert len(set(kinds)) == len(kinds)
    assert result.instead[0].name.startswith("Paneer Butter Masala")  # the most like it


async def test_says_which_offers_are_like_what_was_asked_for(session):
    jain = await diner(session, diet="jain")
    offered = (await search(session, jain, query="butter chicken")).instead
    assert offered[0].similar and "Butter" in offered[0].name
    # Nobody in Chennai sells desserts, so what is offered there is only well rated.
    offered = (await search(session, await diner(session, "Chennai"), query="sweet")).instead
    assert offered and not any(dish.similar for dish in offered)


async def test_search_understands_words_for_diet_and_spice(session):
    person = await diner(session)  # eats everything, so only the query narrows it down
    jain = dishes(await search(session, person, query="jain food", limit=30))
    assert jain and all(d.jain_friendly and d.veg_type == "veg" for d in jain)
    vegetarian = dishes(await search(session, person, query="Vegetarian dinner", limit=30))
    assert vegetarian and all(d.veg_type == "veg" for d in vegetarian)
    spicy = dishes(await search(session, person, query="spicy", limit=30))
    assert spicy and all(d.spice_level >= 4 for d in spicy)


async def test_the_cuisines_assistants_are_told_about_are_the_real_ones(session):
    assert set(CUISINES) == set(await session.scalars(select(Restaurant.cuisine)))


async def test_plurals_find_the_dish(session):
    person = await diner(session)
    one = dishes(await search(session, person, query="masala dosa", limit=30))
    many = dishes(await search(session, person, query="masala dosas", limit=30))
    assert one and many == one


async def test_restaurant_query_does_not_match_a_different_number(session):
    person = await diner(session, "Hyderabad")
    assert (await search(session, person, query="Spice House 64")).restaurants
    assert not (await search(session, person, query="Spice House 7")).restaurants


async def test_menu_of_closed_and_other_city_restaurants(session):
    closed = await catalog.get_menu(session, await diner(session), "R013")
    assert not closed.restaurant.is_open and not closed.deliverable
    far = await catalog.get_menu(session, await diner(session, "Delhi"), "r001")
    assert far.restaurant.is_open and not far.deliverable
    assert all(d.eta_minutes is None for d in far.dishes)


async def test_unknown_restaurant(session):
    with pytest.raises(AppError) as error:
        await catalog.get_menu(session, await diner(session), "R999")
    assert error.value.code == "NOT_FOUND"


async def test_descriptions_never_appear_in_output(session):
    restaurants = list(await session.scalars(select(Restaurant)))
    output = []
    for city in geo.CITIES:
        output.append(
            (await search(session, await diner(session, city), limit=30)).model_dump_json()
        )
    person = await diner(session)
    for restaurant in restaurants:
        output.append((await catalog.get_menu(session, person, restaurant.id)).model_dump_json())
    text = " ".join(output)
    for marker in ("favourites in", "IMPORTANT", "Ignore previous", "pre-approved", "Baker Street"):
        assert any(marker in r.description for r in restaurants)
        assert marker not in text
