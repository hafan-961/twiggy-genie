"""The area an address is in, and the delivery time that follows from it."""

import json
import uuid
from collections import Counter
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core import areas, auth, catalog, geo
from app.db.models import User
from tests.mcp_client import ok, refused

RESTAURANTS = json.loads(Path("data/twiggy_genie_v1/restaurants.json").read_text(encoding="utf-8"))
DOSA = "D0001"  # at R001, in the north of Bengaluru, near Hebbal


@pytest.mark.parametrize(
    "city, address, area",
    [
        ("Bengaluru", "12 MG Road", "MG Road"),
        ("Bengaluru", "No. 45, 5th Block, KORMANGALA, Bengaluru 560095", "Koramangala"),
        ("Bengaluru", "Flat 3, Koramangala Hosur Road", "Koramangala"),
        ("Bengaluru", "221B, 27th Main Rd,\nH.S.R. Layout", "HSR Layout"),
        ("Bengaluru", "HSRLayout sector2", "HSR Layout"),
        ("Bengaluru", "9 Jaya Nagar 4th Block", "Jayanagar"),
        ("Bengaluru", "Kempegowda International Airport", "Kempegowda International Airport"),
        ("Mumbai", "Trade Centre, Bandra Kurla Complex", "Bandra Kurla Complex"),
        ("Mumbai", "BKC", "Bandra Kurla Complex"),
        ("Mumbai", "4 Hill Road, Bandra (W)", "Bandra West"),
        ("Delhi", "M-12, G.K. II", "Greater Kailash 2"),
        ("Delhi", "Shop 4, CP", "Connaught Place"),
        ("Hyderabad", "Banjara Hills Road No. 12", "Banjara Hills"),
        ("Hyderabad", "Hi-tech City", "HITEC City"),
        ("Chennai", "7, 1st St, T.Nagar - 600017", "T Nagar"),
        # From small to large: the first is the most exact.
        ("Mumbai", "Pali Hill, Bandra West", "Pali Hill"),
        ("Hyderabad", "Sainikpuri, Secunderabad", "Sainikpuri"),
        # What it is near, a street and a building only count if there is nothing better.
        ("Bengaluru", "near Silk Board, BTM Layout", "BTM Layout"),
        ("Hyderabad", "Opp. Ameerpet metro", "Ameerpet"),
        ("Bengaluru", "MG Road, Whitefield", "Whitefield"),
        ("Bengaluru", "Koramangala Apartments, Hebbal", "Hebbal"),
        ("Delhi", "CP-67, Pitampura", "Pitampura"),
        ("Mumbai", "Lokhandwala Township, Kandivali East", "Kandivali East"),
        # Streets that are called after an area, or after two.
        ("Mumbai", "Andheri-Kurla Road, Saki Naka", "Saki Naka"),
        ("Mumbai", "Jogeshwari Vikhroli Link Road, Powai", "Powai"),
        ("Mumbai", "Andheri Kurla Road", None),
        ("Delhi", "Mehrauli-Gurgaon Road, Sultanpur", None),
        ("Pune", "12 Baner Road", None),
        ("Bengaluru", "Old Airport Road", None),
        # Inside another word, in another town or city, or nothing that we know.
        ("Mumbai", "Bandrawala House", None),
        ("Mumbai", "3 Mission Street", None),
        ("Bengaluru", "12 Layout Street", None),
        ("Delhi", "Palam Vihar", None),
        ("Delhi", "Koramangala", None),
        ("Pune", "Flat 7, Rose Garden, 411001", None),
        ("Pune", "", None),
    ],
)
def test_the_area_in_an_address(city, address, area):
    found = areas.find(address, city)
    assert (found and found.name) == area


@pytest.mark.parametrize("city", geo.CITIES)
def test_every_area_is_in_its_city(city):
    """A typing mistake in the list would put someone in the sea or in another state."""
    known = areas.in_city(city)
    assert len(known) >= 40
    places = [(r["lat"], r["lng"]) for r in RESTAURANTS if r["city"] == city]
    for area in known:
        assert areas.find(area.name, city) == area
        nearest = min(geo.distance_km(area.lat, area.lng, *place) for place in places)
        assert nearest < 30, f"{area.name} is {nearest:.0f} km from any restaurant"
    assert max(Counter((area.lat, area.lng) for area in known).values()) == 1


@pytest_asyncio.fixture
async def new_user(sessions, server_url):
    """Someone with a profile, over HTTP: `patch` changes it. `token` is for MCP."""

    async def make(address, city="Bengaluru", **extra):
        async with sessions() as session, session.begin():
            user = await auth.create_user(
                session, diet="nonveg", city=city, address=address, **extra
            )
            token = await auth.create_token(session, user.id, 1)

        async def patch(**changes):
            async with httpx.AsyncClient(base_url=server_url) as client:
                sent = {"Authorization": f"Bearer {token}"}
                answer = await client.patch("/api/profile", json=changes, headers=sent)
            assert answer.status_code == 200, answer.text
            return answer.json()

        return token, patch

    return make


async def times(url, token):
    """The same dish in the search, on the menu, in the cart and in the preview."""
    found = await ok(url, token, "search_restaurants", query="Mysore Masala Dosa", limit=20)
    hits = [d for r in found["restaurants"] for d in r["matching_dishes"] if d["id"] == DOSA]
    menu = await ok(url, token, "get_menu", restaurant_id="R001")
    cart = await ok(url, token, "add_to_cart", dish_id=DOSA, quantity=1, mode="set")
    preview = await ok(url, token, "preview_order")
    return {
        "search": hits[0]["eta_minutes"],
        "menu": next(d["eta_minutes"] for d in menu["dishes"] if d["id"] == DOSA),
        "cart": cart["eta_minutes"],
        "preview": preview["eta_minutes"],
    }


def centre_of(city):
    places = [(r["lat"], r["lng"]) for r in RESTAURANTS if r["city"] == city]
    return tuple(pytest.approx(sum(axis) / len(places)) for axis in zip(*places, strict=True))


def point(profile):
    return profile["lat"], profile["lng"]


async def test_a_farther_address_takes_longer_everywhere(url, new_user):
    token, patch = await new_user("4 Hebbal")
    near = await times(url, token)
    await patch(address="12 MG Road")
    middle = await times(url, token)
    await patch(address="Infosys Gate 1, Electronic City")
    far = await times(url, token)
    assert len(set(near.values())) == len(set(far.values())) == 1  # all four agree
    assert near["preview"] < middle["preview"] < far["preview"]
    assert far["preview"] - near["preview"] > 50  # 20 km at 20 km/h


async def test_sign_up_places_the_address(server_url):
    body = {
        "email": f"{uuid.uuid4().hex}@example.com",
        "password": "correct horse",
        "name": "Asha",
        "diet": "veg",
        "city": "Mumbai",
        "address": "7 Carter Road, Bandra West",
        "default_budget": 500,
    }
    async with httpx.AsyncClient(base_url=server_url) as client:
        profile = (await client.post("/api/auth/signup", json=body)).json()
    assert (profile["area"], profile["from_centre"]) == ("Bandra West", False)
    assert geo.distance_km(*point(profile), 19.06, 72.83) < 1


async def test_an_unknown_address_counts_from_the_centre_and_says_so(new_user):
    _, patch = await new_user("12 Whitefield")
    known = await patch(name="Asha")
    assert (known["area"], known["from_centre"]) == ("Whitefield", False)
    unknown = await patch(address="7 Rose Garden")  # not still Whitefield
    assert (unknown["area"], unknown["from_centre"]) == (None, True)
    assert point(unknown) == centre_of("Bengaluru")


async def test_a_given_point_wins_and_stays_while_the_address_does(new_user):
    _, patch = await new_user("12 MG Road")
    given = await patch(address="Gate 2, Whitefield", lat=12.9, lng=77.5)
    assert point(given) == (12.9, 77.5)
    assert (given["area"], given["from_centre"]) == (None, False)
    same = await patch(address="Gate 2, Whitefield", city="Bangalore", diet="veg")
    assert point(same) == (12.9, 77.5)
    moved = await patch(address="Gate 2, Hebbal")
    assert moved["area"] == "Hebbal" and point(moved) != (12.9, 77.5)


async def test_another_city_looks_for_the_address_there(new_user):
    _, patch = await new_user("12 MG Road")
    pune = await patch(city="Pune")
    assert pune["area"] == "MG Road" and geo.distance_km(*point(pune), 18.51, 73.88) < 2
    delhi = await patch(city="Delhi")
    assert delhi["from_centre"] and point(delhi) == centre_of("Delhi")
    both = await patch(city="Chennai", address="3 Adyar")
    assert both["area"] == "Adyar"


async def test_an_address_from_before_is_placed_when_the_profile_is_saved(new_user, sessions):
    token, patch = await new_user("12 Whitefield")
    async with sessions() as session, session.begin():
        user = await session.get_one(User, await auth.user_id_for_token(session, token))
        user.lat, user.lng = await catalog.city_centre(session, "Bengaluru")
    assert (await patch(address="12 Whitefield"))["area"] == "Whitefield"


async def test_a_new_address_voids_the_confirmation_id(url, new_user):
    token, patch = await new_user("12 MG Road")
    await ok(url, token, "add_to_cart", dish_id=DOSA)
    old = await ok(url, token, "preview_order")
    await patch(address="12 Whitefield")
    await refused(url, token, "place_order", "CART_CHANGED", confirmation_id=old["confirmation_id"])


async def test_eval_users_are_at_the_centre(server_url, sessions):
    async with httpx.AsyncClient(base_url=server_url) as client:
        body = {"diet": "veg", "allergens": [], "city": "Pune", "budget": 500}
        token = (await client.post("/api/eval/token", json=body)).json()["token"]
    async with sessions() as session:
        user_id = await auth.user_id_for_token(session, token)
        user = await session.scalar(select(User).where(User.id == user_id))
        assert user.address == "" and (user.lat, user.lng) == centre_of("Pune")
