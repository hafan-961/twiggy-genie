"""The address lines, pin code and phone number: what is accepted, kept and shown to whom. Also what
else can go wrong in the sign-up form: two at the same moment, and a password sent back."""

import asyncio
import uuid

import httpx
import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select, text

from app.api.account import EvalProfile
from app.core import auth, contact
from app.db.models import PendingLogin, User
from tests.conftest import TEST_DATABASE_URL
from tests.mcp_client import client, ok

PHONE = "9876543210"
NEW = {
    "address": "Flat 4, Rose Villa",
    "address_line2": "Koramangala",
    "pin_code": "560034",
    "phone": PHONE,
}


def account(**extra):
    return {
        "email": f"{uuid.uuid4().hex}@example.com",
        "password": "correct horse",
        "name": "Asha Rao",
        "diet": "nonveg",
        "city": "Bengaluru",
        "address": "12 MG Road",
        "default_budget": 500,
        **extra,
    }


@pytest_asyncio.fixture
async def api(app, server_url):
    app.state.rate_limits.clear()  # all tests come from one address
    async with httpx.AsyncClient(base_url=server_url) as http:
        yield http


async def sign_up(api, **extra):
    """The new profile, and a way to change it."""
    created = await api.post("/api/auth/signup", json=account(**extra))
    assert created.status_code == 201, created.text
    headers = {"Cookie": f"twiggy_session={created.cookies['twiggy_session']}"}
    api.cookies.clear()

    async def patch(**changes):
        return await api.patch("/api/profile", json=changes, headers=headers)

    return created.json(), patch, headers


@pytest.mark.parametrize(
    "given",
    [
        *("9876543210", "+91 98765 43210", "+91-98765-43210", "919876543210", "09876543210"),
        *("0091 98765 43210", "+91 (0) 98765.43210", "\u202a+91 98765\u201143210\u202c"),
    ],
)
def test_a_phone_number_is_kept_as_10_digits(given):
    assert contact.check_phone(given) == PHONE


@pytest.mark.parametrize(
    "given",
    [
        *("", "987654321", "98765432101", "5876543210", "0000000000", "+1 415 555 2671"),
        *("+65 9123 4567", "+91 91234 5678", "98765x43210", "९८७६५४३२१०", "9876543210, 9876543211"),
    ],
)
def test_what_is_no_indian_mobile_number(given):
    with pytest.raises(ValueError, match="10 digits"):
        contact.check_phone(given)


def test_a_number_that_starts_with_91_stays_whole():
    assert contact.check_phone("9198765432") == "9198765432"


def test_pin_codes():
    assert contact.check_pin_code(" 560 001 ") == "560001"
    for wrong in ("", "56001", "5600011", "060001", "56000a", "५६०००१"):
        with pytest.raises(ValueError, match="6 digits"):
            contact.check_pin_code(wrong)


@pytest.mark.parametrize(
    "line1, line2, pin_code, written",
    [
        ("4 Hebbal", "", "560024", "4 Hebbal, Bengaluru 560024"),
        ("Flat 4", "Hebbal", "560024", "Flat 4, Hebbal, Bengaluru 560024"),
        ("Flat 4", "Hebbal, bengaluru", "560024", "Flat 4, Hebbal, bengaluru, 560024"),
        ("4 Hebbal, Bengaluru 560024", "", "560024", "4 Hebbal, Bengaluru 560024, Bengaluru"),
        ("4 Hebbal", "", None, "4 Hebbal"),  # from before: as it was typed
        ("", "", None, "Central Bengaluru"),  # eval users
    ],
)
def test_the_address_on_one_line(line1, line2, pin_code, written):
    assert contact.full_address(line1, line2, "Bengaluru", pin_code) == written


async def test_sign_up_keeps_them_and_the_profile_changes_them(api):
    created, patch, _ = await sign_up(
        api, address=" 12  MG Road ", address_line2=" ", pin_code="560 001", phone="+91 98765 43210"
    )
    assert {key: created[key] for key in NEW} == {
        "address": "12 MG Road",
        "address_line2": "",
        "pin_code": "560001",
        "phone": PHONE,
    }
    changed = (await patch(**NEW)).json()
    assert changed.items() >= NEW.items()
    assert changed["area"] == "Koramangala"  # named on the second line
    for wrong in ({"address": " "}, {"pin_code": ""}, {"phone": "12345"}, {"address": "a" * 301}):
        refused = await patch(**wrong)
        assert refused.status_code == 422, wrong
    assert (await patch(pin_code=None, phone=None)).json() == changed  # null changes nothing
    without = (await patch(address_line2="")).json()
    assert without["address_line2"] == "" and without["from_centre"]


async def test_a_script_may_leave_them_out_but_not_get_them_wrong(api):
    created, _, _ = await sign_up(api)
    assert (created["address_line2"], created["pin_code"], created["phone"]) == ("", None, None)
    for wrong in ({"pin_code": "0560001"}, {"phone": "5876543210"}):
        refused = await api.post("/api/auth/signup", json=account(**wrong))
        assert refused.status_code == 422


async def test_the_eval_token_is_as_in_the_brief(api, url):
    assert set(EvalProfile.model_fields) == {"diet", "allergens", "city", "budget"}
    body = {"diet": "veg", "allergens": ["peanut"], "city": "Pune", "budget": 500}
    made = await api.post("/api/eval/token", json=body)
    assert made.status_code == 200 and set(made.json()) == {"token"}
    cart = await ok(url, made.json()["token"], "view_cart")
    assert cart["limits"]["address"] == "Central Pune"


async def test_the_whole_address_is_on_the_order_and_the_phone_nowhere(api, url):
    _, patch, headers = await sign_up(api, **NEW)
    token = (await api.post("/api/tokens", headers=headers)).json()["token"]
    written = "Flat 4, Rose Villa, Koramangala, Bengaluru 560034"
    seen = []

    async with client(url, token) as session:

        async def use(tool, **arguments):
            result = await session.call_tool(tool, arguments)
            assert not result.isError, result.content
            seen.append(result.model_dump_json())
            return result.structuredContent

        seen.append((await session.list_tools()).model_dump_json())
        found = await use("search_restaurants", max_price=300)
        dish = found["restaurants"][0]["matching_dishes"][0]
        await use("get_menu", restaurant_id=found["restaurants"][0]["id"])
        await use("add_to_cart", dish_id=dish["id"])
        assert (await use("view_cart"))["limits"]["address"] == written
        preview = await use("preview_order")
        assert preview["address"] == written
        # A pin code is part of the address, so another one needs another yes. A phone number isn't.
        assert (await patch(phone="9123456789")).status_code == 200
        order = await use(
            "place_order",
            confirmation_id=preview["confirmation_id"],
            **dict.fromkeys(preview["requires"], True),
        )
        assert order["address"] == written
        await use("track_order", order_id=order["order_id"])
        await use("cancel_order", order_id=order["order_id"])
    assert len(seen) == 9
    for number in (PHONE, "9123456789"):
        assert number not in "".join(seen)
    assert '"phone' not in "".join(seen)

    # Nor does anyone else get it over the API.
    other, _, theirs = await sign_up(api)
    assert other["phone"] is None
    for path in ("/api/profile", "/api/cart"):
        assert "9123456789" not in (await api.get(path, headers=theirs)).text


def test_the_migration_keeps_old_accounts(sessions):
    """In a schema of its own, next to the tables of the other tests."""
    schema = "old_accounts"
    engine = create_engine(TEST_DATABASE_URL)
    config = Config("alembic.ini")
    config.attributes["database_url"] = f"{TEST_DATABASE_URL}?options=-csearch_path%3D{schema}"
    try:
        with engine.begin() as db:
            db.execute(text(f"CREATE SCHEMA {schema}"))
        command.upgrade(config, "552502eef09e")
        with engine.begin() as db:
            db.execute(
                text(
                    f"INSERT INTO {schema}.users (email, name, diet, city, address, lat, lng) "
                    "VALUES ('old@example.com', 'Old', 'veg', 'Pune', '7 FC Road', 18.5, 73.8)"
                )
            )
        command.upgrade(config, "head")
        with engine.begin() as db:
            row = db.execute(text(f"SELECT * FROM {schema}.users")).mappings().one()
        assert (row["address"], row["address_line2"]) == ("7 FC Road", "")
        assert (row["pin_code"], row["phone"]) == (None, None)
        command.downgrade(config, "552502eef09e")
        with engine.begin() as db:
            row = db.execute(text(f"SELECT * FROM {schema}.users")).mappings().one()
        assert row["address"] == "7 FC Road" and "phone" not in row
    finally:
        with engine.begin() as db:
            db.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        engine.dispose()


async def test_an_account_from_before_keeps_working(api, sessions, url):
    async with sessions() as session, session.begin():
        user = await auth.create_user(session, diet="nonveg", city="Pune", address="7 Kothrud")
        token = await auth.create_token(session, user.id, 1)
    assert (await ok(url, token, "view_cart"))["limits"]["address"] == "7 Kothrud"
    headers = {"Authorization": f"Bearer {token}"}
    saved = await api.patch(
        "/api/profile", json={"pin_code": "411038", "phone": PHONE}, headers=headers
    )
    assert saved.status_code == 200 and saved.json()["address"] == "7 Kothrud"
    limits = (await ok(url, token, "view_cart"))["limits"]
    assert limits["address"] == "7 Kothrud, Pune 411038"


async def test_two_sign_ups_with_one_email_at_the_same_moment(api, sessions, monkeypatch, caplog):
    async def nobody(*_):
        return False

    # As it is when both look before either has written.
    monkeypatch.setattr(auth, "_email_has_account", nobody)
    body = account()
    answers = await asyncio.gather(*(api.post("/api/auth/signup", json=body) for _ in range(3)))
    assert sorted(answer.status_code for answer in answers) == [201, 409, 409]
    refused = [answer.json() for answer in answers if answer.status_code == 409]
    assert {each["code"] for each in refused} == {"EMAIL_TAKEN"}
    assert "argon2" not in caplog.text
    async with sessions() as session:
        count = select(func.count()).select_from(User).where(User.email == body["email"])
        assert await session.scalar(count) == 1


async def test_a_google_sign_up_whose_email_is_taken_meanwhile_goes_without(sessions, monkeypatch):
    async def nobody(*_):
        return False

    body = account()
    profile = {key: body[key] for key in ("name", "diet", "city", "address", "default_budget")}
    async with sessions() as session, session.begin():
        await auth.signup(session, body["email"], body["password"], **profile)
        session.add(
            PendingLogin(
                token_hash=auth.hash_token(body["email"]),
                provider="google",
                subject=body["email"],
                email=body["email"],
                expires_at=func.now() + text("interval '1 hour'"),
            )
        )
    monkeypatch.setattr(auth, "_email_has_account", nobody)
    async with sessions() as session, session.begin():
        user = await auth.finish_signup(session, body["email"], **profile, phone=PHONE)
        assert (user.email, user.name, user.phone) == (None, "Asha Rao", PHONE)


async def test_a_refused_sign_up_does_not_send_back_what_was_typed(api):
    typed = {"password": "hunter2", "phone": "98765000"}
    refused = await api.post("/api/auth/signup", json=account(**typed))
    assert refused.status_code == 422
    assert {each["loc"][-1] for each in refused.json()["detail"]} == {"password", "phone"}
    # With a field missing, FastAPI would send the whole form back.
    missing = {key: value for key, value in account(password="hunter2222").items() if key != "city"}
    for answer in (
        refused,
        await api.post("/api/auth/signup", json=missing),
        await api.post("/api/auth/login", json={"password": "hunter2"}),
        await api.post("/api/auth/login", content='{"password": "hunter2",'),
    ):
        assert answer.status_code == 422
        assert "hunter2" not in answer.text and "98765000" not in answer.text
        assert all(set(each) == {"type", "loc", "msg"} for each in answer.json()["detail"])
