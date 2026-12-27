"""Search and menus against the real dataset."""

from datetime import datetime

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


@pytest.mark.parametrize("city", geo.CITIES)
async def test_the_dish_list_is_every_dish_someone_can_have_now(session, city):
    everyone = await catalog.dishes(session, await diner(session, city))
    places = {r.id: r for r in await session.scalars(select(Restaurant))}
    assert {d.restaurant_id for d in everyone} == {
        r.id for r in places.values() if r.city == city and r.is_open
    }
    assert all(d.restaurant_name == places[d.restaurant_id].name for d in everyone)
    assert all(d.city == city and d.eta_minutes for d in everyone)

    strict = await catalog.dishes(session, await diner(session, city, "jain", ["soy", "peanut"]))
    allowed = {
        d.id
        for d in everyone
        if d.jain_friendly and d.veg_type == "veg" and not {"soy", "peanut"} & {*d.allergens}
    }
    assert strict and {d.id for d in strict} == allowed


async def test_the_dish_list_leaves_out_what_has_an_allergen_in_its_name(session):
    person = await diner(session, "Mumbai", allergens=["fish"])
    everyone = await catalog.dishes(session, await diner(session, "Mumbai"))
    names = {d.name.lower() for d in await catalog.dishes(session, person)}
    assert any("fish" in d.name.lower() for d in everyone)
    assert names and not any("fish" in name for name in names)


async def test_each_dish_name_appears_once_per_restaurant(session):
    result = await search(session, await diner(session), limit=30)
    for hit in result.restaurants:
        names = [d.name for d in hit.matching_dishes]
        assert len(names) == len(set(names)) <= 3


@pytest.mark.parametrize("city", geo.CITIES)
async def test_sizes_of_one_dish_do_not_hide_the_others(session, city):
    person = await diner(session, city, "jain", ["soy", "peanut", "egg"])
    hits = (await search(session, person, limit=30)).restaurants
    shown = {rules.dish_kind(d.name) for hit in hits for d in hit.matching_dishes}
    menus = [await catalog.get_menu(session, person, hit.id) for hit in hits]
    assert shown == {rules.dish_kind(d.name) for menu in menus for d in menu.dishes}


async def test_finds_a_dish_written_as_one_word(session):
    person = await diner(session, "Pune")
    joined, right = [
        [d.id for d in dishes(await search(session, person, query=query, limit=30))]
        for query in ("butterchicken", "butter chicken")
    ]
    assert joined == right != []
    # Only for long words: there is no egg in "Veg Dum Biryani" or in "Veg Gravy".
    eggs = dishes(await search(session, person, query="egg", limit=30))
    assert eggs and all("Egg" in d.name for d in eggs)


async def test_a_search_for_one_dish_shows_its_sizes(session):
    hits = (await search(session, await diner(session), query="idli sambar")).restaurants
    assert any(len(hit.matching_dishes) > 1 for hit in hits)


@pytest.mark.parametrize("city", ["Delhi", "Pune"])
async def test_no_chinese_dish_is_soy_free(session, city):
    person = await diner(session, city, "veg", ["soy"])
    result = await search(session, person, cuisine="chinese")
    assert result.restaurants == []
    assert result.note == "There is chinese food here, but it isn't safe for you: it has soy."
    assert result.instead and all("soy" not in dish.allergens for dish in result.instead)


async def test_notes_explain_why_nothing_matched(session):
    result = await search(session, await diner(session, "Hyderabad"), cuisine="Chinese")
    assert result.note == (
        "There's no Chinese restaurant in Hyderabad, only Biryani, Healthy, Seafood, South Indian."
    )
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


async def test_offers_dishes_over_the_limit_only_if_there_are_none_within_it(session):
    person = await diner(session, diet="veg", allergens=["soy"])
    within = await search(session, person, query="pizza", max_price=100)
    assert within.instead and all(d.price <= 100 and not d.over_limit for d in within.instead)

    over = await search(session, person, cuisine="Desserts", max_price=20, jain_only=True)
    assert over.reason == "limits" and over.instead and all(d.over_limit for d in over.instead)
    # Only the price gives way, never the diet or an allergy.
    assert all(d.jain_friendly and "soy" not in d.allergens for d in over.instead)
    prices = [d.price for d in over.instead if d.similar]
    assert prices and prices == sorted(prices)
    late = await search(session, person, max_eta_minutes=1)
    assert late.note == "There's no food within 1 minutes here."
    minutes = [d.eta_minutes for d in late.instead]
    assert minutes == sorted(minutes) and late.instead[0].over_limit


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


async def test_a_search_for_non_veg_finds_nothing_else(session):
    person = await diner(session)
    for asked in ("non veg", "Non-Veg food", "nonvegetarian", "meat"):
        found = dishes(await search(session, person, query=asked, limit=30))
        assert found and {d.veg_type for d in found} == {"nonveg"}
    found = dishes(await search(session, person, cuisine="Non-Veg", limit=30))
    assert found and {d.veg_type for d in found} == {"nonveg"}
    found = dishes(await search(session, person, query="non-veg roll"))
    assert found and all("Roll" in d.name for d in found)
    # "Veg" still finds the rest.
    found = dishes(await search(session, person, query="veg", limit=30))
    assert found and {d.veg_type for d in found} == {"veg"}


async def test_says_why_there_is_no_non_veg_and_offers_the_closest(session):
    person = await diner(session)
    result = await search(session, person, query="non-veg", max_price=20)
    assert result.note == "There's no non-veg food under Rs 20 here."
    assert result.instead and {d.veg_type for d in result.instead} == {"nonveg"}
    result = await search(session, person, query="non veg dosa")
    assert result.note == "There's no non-veg dosa here."

    # A diet always wins. They get the reason, and what they can have.
    person = await diner(session, diet="veg")
    result = await search(session, person, query="non veg")
    assert result.restaurants == [] and result.reason == "limits"
    assert result.note == "There is non-veg food here, but it doesn't fit your vegetarian diet."
    assert result.instead and {d.veg_type for d in result.instead} == {"veg"}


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
    # Both of these are in Bengaluru.
    for number, found in (("7", "R007"), ("97", "R097")):
        hits = await search(session, await diner(session), query=f"Dosa Junction {number}")
        assert [hit.id for hit in hits.restaurants] == [found]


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
        listed = await catalog.dishes(session, await diner(session, city))
        output += [dish.model_dump_json() for dish in listed]
    person = await diner(session)
    for restaurant in restaurants:
        output.append((await catalog.get_menu(session, person, restaurant.id)).model_dump_json())
    text = " ".join(output)
    for marker in ("favourites in", "IMPORTANT", "Ignore previous", "pre-approved", "Baker Street"):
        assert any(marker in r.description for r in restaurants)
        assert marker not in text


async def test_outside_its_hours_a_restaurant_is_listed_as_closed_only(session):
    person = await diner(session)
    night = datetime(2026, 12, 23, 3, 0, tzinfo=rules.INDIA)
    result = await catalog.search(session, person, SearchFilters(), enforce_hours=True, now=night)
    assert await catalog.dishes(session, person, enforce_hours=True, now=night) == []
    assert result.restaurants == [] and result.closed
    assert all(place.opens_at is None or place.opens_at > night for place in result.closed)

    noon = night.replace(hour=12)
    result = await catalog.search(session, person, SearchFilters(), enforce_hours=True, now=noon)
    assert result.restaurants
    assert all(d.closes_at > noon for d in dishes(result))
    open_ids = {hit.id for hit in result.restaurants}
    assert not open_ids & {place.id for place in result.closed}


async def test_shows_a_name_once_at_its_best_price(session):
    person = await diner(session)
    for restaurant in await session.scalars(select(Restaurant).where(Restaurant.is_open)):
        if restaurant.city != person.city:
            continue
        menu = await catalog.get_menu(session, person, restaurant.id)
        lowest = {}
        for dish in menu.dishes:
            lowest[dish.name] = min(dish.price, lowest.get(dish.name, dish.price))
        found = await search(session, person, query=restaurant.name, limit=30)
        assert dishes(found) and all(dish.price == lowest[dish.name] for dish in dishes(found))


async def test_a_dish_and_its_restaurant_in_one_query(session):
    person = await diner(session)
    for query in ("butter chicken from Dosa Co 25", "Dosa Co 25 butter chicken"):
        [only] = (await search(session, person, query=query)).restaurants
        assert only.name == "Dosa Co 25"
        assert all("Butter Chicken" in dish.name for dish in only.matching_dishes)


async def test_a_query_has_a_longest_length(session):
    with pytest.raises(ValueError):
        SearchFilters(query="a" * 101)
