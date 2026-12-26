"""Logging in with Google, Facebook or X, and what one user can see of another."""

import uuid
from datetime import UTC, datetime, timedelta
from http.cookies import SimpleCookie
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import update

from app.config import Settings
from app.core import conversations
from app.core.errors import AppError
from app.db.models import PendingLogin, User
from tests import fake_providers

PROFILE = {
    "name": "Asha",
    "diet": "jain",
    "city": "Pune",
    "allergens": ["peanut"],
    "address": "7 FC Road",
    "default_budget": 400,
}


class Browser:
    """Keeps cookies. httpx wouldn't send ours back: they are for https only."""

    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.cookies: dict[str, str] = {}

    async def go(self, method: str, path: str, **rest) -> httpx.Response:
        sent = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
        response = await self.client.request(method, path, headers={"Cookie": sent}, **rest)
        for line in response.headers.get_list("set-cookie"):
            for name, cookie in SimpleCookie(line).items():
                if cookie["max-age"] == "0":
                    self.cookies.pop(name, None)
                else:
                    self.cookies[name] = cookie.value
        self.client.cookies.clear()
        return response

    async def social(self, provider: str, me: dict) -> str:
        """Log in with a provider, and return where that ends."""
        started = await self.go("GET", f"/api/auth/{provider}/start")
        assert started.status_code == 303
        params = fake_providers.agree(started.headers["location"], me)
        back = await self.go("GET", f"/api/auth/{provider}/callback", params=params)
        assert back.status_code == 303
        return back.headers["location"]

    async def pending(self) -> dict | None:
        return (await self.go("GET", "/api/auth/options")).json()["pending"]

    async def profile(self) -> dict:
        response = await self.go("GET", "/api/profile")
        assert response.status_code == 200, response.text
        return response.json()


@pytest_asyncio.fixture
async def browser(app, server_url):
    """Makes browsers, each with its own cookies."""
    app.state.rate_limits.clear()  # all tests come from one address
    async with httpx.AsyncClient(base_url=server_url) as client:
        yield lambda: Browser(client)


def new_email() -> str:
    return f"{uuid.uuid4().hex}@example.com"


def google(email: str | None = None, *, sub: str | None = None, verified: bool = True) -> dict:
    me = {"sub": sub or uuid.uuid4().hex, "email": email, "email_verified": verified}
    return me | {"name": "Asha Rao"}


async def test_the_way_to_each_provider(browser):
    for provider, host in (
        ("google", "accounts.google.com"),
        ("facebook", "www.facebook.com"),
        ("x", "x.com"),
    ):
        started = await browser().go("GET", f"/api/auth/{provider}/start")
        url = urlsplit(started.headers["location"])
        query = parse_qs(url.query)
        assert (url.scheme, url.hostname) == ("https", host)
        callback = f"https://twiggy.example.com/api/auth/{provider}/callback"
        assert query["redirect_uri"] == [callback]
        assert "secret" not in started.headers["location"]
        assert query.get("code_challenge_method") == (None if provider == "facebook" else ["S256"])
        cookie = started.headers["set-cookie"].lower()
        assert all(word in cookie for word in ("httponly", "secure", "samesite=lax"))


async def test_signing_up_logging_in_and_out_with_google(browser):
    person, email = browser(), new_email()
    me = google(email.upper())
    assert await person.social("google", me) == "/"
    # Google knows them, but they are nobody here until they have said what they eat.
    assert (await person.go("GET", "/api/profile")).status_code == 401
    # Their name is there to be filled in for them, but what they are called is up to them.
    known = {"provider": "google", "email": email, "name": "Asha Rao", "has_account": False}
    assert await person.pending() == known
    for wrong in ({"diet": "keto"}, {"address": ""}, {"default_budget": None}, {"name": "@sha"}):
        refused = await person.go("POST", "/api/auth/finish", json=PROFILE | wrong)
        assert refused.status_code == 422
    created = await person.go("POST", "/api/auth/finish", json=PROFILE)
    assert created.status_code == 201
    assert created.json().items() >= PROFILE.items()
    assert created.json()["email"] == email and created.json()["providers"] == ["google"]
    assert await person.pending() is None

    assert (await person.go("POST", "/api/auth/logout")).status_code == 204
    assert (await person.go("GET", "/api/profile")).status_code == 401
    # Next time they are straight in, also with another address at Google.
    again = browser()
    assert await again.social("google", me | {"email": new_email()}) == "/"
    assert await again.profile() == created.json()
    changed = await again.go("PATCH", "/api/profile", json={"diet": "veg", "default_budget": 250})
    assert (changed.json()["diet"], changed.json()["default_budget"]) == ("veg", 250)
    assert (await again.profile())["address"] == PROFILE["address"]


async def test_the_name_for_an_account_from_before_we_asked(browser, sessions):
    person, me = browser(), google()
    await person.social("google", me)
    user_id = (await person.go("POST", "/api/auth/finish", json=PROFILE)).json()["id"]
    await person.social("google", me)
    assert (await person.profile())["name"] == "Asha"  # the one they chose stays
    async with sessions() as session, session.begin():
        await session.execute(update(User).where(User.id == user_id).values(name=""))
    await person.social("google", me | {"name": "Asha <Rao> 🙂"})
    assert (await person.profile())["name"] == "Asha Rao"


async def test_without_an_email(browser):
    ids = set()
    for provider, me in (
        ("x", {"data": {"id": uuid.uuid4().hex}}),
        ("x", {"data": {"id": uuid.uuid4().hex, "confirmed_email": ""}}),
        ("facebook", {"id": uuid.uuid4().hex}),
        ("google", google(new_email(), verified=False)),
    ):
        person = browser()
        assert await person.social(provider, me) == "/"
        assert (await person.pending())["email"] is None
        created = (await person.go("POST", "/api/auth/finish", json=PROFILE)).json()
        assert (created["email"], created["providers"]) == (None, [provider])
        again = browser()
        await again.social(provider, me)
        assert (await again.profile())["id"] == created["id"]
        ids.add(created["id"])
    assert len(ids) == 4


async def test_an_email_that_has_an_account_needs_its_password(browser):
    owner, email = browser(), new_email()
    account = {"email": email, "password": "correct horse", **PROFILE}
    user_id = (await owner.go("POST", "/api/auth/signup", json=account)).json()["id"]

    person, me = browser(), {"id": uuid.uuid4().hex, "email": email}
    assert await person.social("facebook", me) == "/"
    assert (await person.go("GET", "/api/profile")).status_code == 401
    assert (await person.pending())["has_account"] is True
    wrong = await person.go("POST", "/api/auth/connect", json={"password": "a wrong guess"})
    assert wrong.json()["code"] == "BAD_LOGIN"
    right = await person.go("POST", "/api/auth/connect", json={"password": "correct horse"})
    assert (right.json()["id"], right.json()["providers"]) == (user_id, ["facebook"])

    again = browser()
    await again.social("facebook", me)
    assert (await again.profile())["id"] == user_id
    assert (await owner.go("POST", "/api/auth/login", json=account)).json()["id"] == user_id


async def test_an_email_someone_else_took_first_is_no_dead_end(browser):
    email = new_email()
    squatter = {"email": email, "password": "correct horse", **PROFILE}
    taken = (await browser().go("POST", "/api/auth/signup", json=squatter)).json()
    person = browser()
    await person.social("google", google(email))
    created = (await person.go("POST", "/api/auth/finish", json=PROFILE)).json()
    assert created["email"] is None and created["id"] != taken["id"]


async def test_the_email_of_an_account_without_a_password(browser):
    email = new_email()
    person = browser()
    await person.social("google", google(email))
    await person.go("POST", "/api/auth/finish", json=PROFILE)

    other = browser()
    assert await other.social("facebook", {"id": "1", "email": email}) == "/?login=use_google"
    assert await other.pending() is None
    guess = {"email": email, "password": "any password"}
    login = await other.go("POST", "/api/auth/login", json=guess)
    assert (login.status_code, login.json()["code"]) == (401, "BAD_LOGIN")
    signup = await other.go("POST", "/api/auth/signup", json=guess | PROFILE)
    assert signup.json()["code"] == "EMAIL_TAKEN"


async def test_a_callback_that_this_browser_did_not_ask_for(browser):
    attacker = browser()
    started = await attacker.go("GET", "/api/auth/google/start")
    params = fake_providers.agree(started.headers["location"], google(new_email()))
    path = "/api/auth/google/callback"

    victim = browser()  # follows a link with the attacker's code
    back = await victim.go("GET", path, params=params)
    assert back.headers["location"] == "/?login=login_failed"
    await victim.go("GET", "/api/auth/google/start")  # and with a login of their own under way
    back = await victim.go("GET", path, params=params)
    assert back.headers["location"] == "/?login=login_failed"
    assert not victim.cookies
    # Nor does it work at another provider's address.
    back = await attacker.go("GET", "/api/auth/x/callback", params=params)
    assert back.headers["location"] == "/?login=login_failed"


async def test_logins_that_fail(browser, app, monkeypatch):
    for answer, where in (
        ({"error": "access_denied"}, "login_cancelled"),
        ({"error": "server_error"}, "login_failed"),
        ({}, "login_failed"),
        ({"code": "made up"}, "login_failed"),
    ):
        person = browser()
        started = await person.go("GET", "/api/auth/x/start")
        state = parse_qs(urlsplit(started.headers["location"]).query)["state"][0]
        back = await person.go("GET", "/api/auth/x/callback", params={"state": state} | answer)
        assert back.headers["location"] == f"/?login={where}"
        assert not person.cookies

    # Without keys a provider is neither shown nor used.
    monkeypatch.setattr(app.state.settings, "x_client_secret", None)
    options = await browser().go("GET", "/api/auth/options")
    assert options.json()["providers"] == ["google", "facebook"]
    started = await browser().go("GET", "/api/auth/x/start")
    assert started.headers["location"] == "/?login=login_failed"
    assert (await browser().go("GET", "/api/auth/myspace/start")).status_code == 422


def test_empty_keys_count_as_none():
    assert Settings(_env_file=None, x_client_id="id", x_client_secret="").login_keys("x") is None


async def test_a_signup_is_used_once_and_runs_out(browser, sessions):
    assert (await browser().go("POST", "/api/auth/finish", json=PROFILE)).status_code == 409
    me = google(new_email())
    first, second = browser(), browser()
    await first.social("google", me)
    await second.social("google", me)
    kept = dict(first.cookies)
    assert (await first.go("POST", "/api/auth/finish", json=PROFILE)).status_code == 201
    first.cookies = kept
    for used in (first, second):
        again = await used.go("POST", "/api/auth/finish", json=PROFILE)
        assert again.json()["code"] == "SIGNUP_EXPIRED"

    late = browser()
    await late.social("google", google(new_email()))
    async with sessions() as session, session.begin():
        await session.execute(
            update(PendingLogin).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
        )
    assert await late.pending() is None
    again = await late.go("POST", "/api/auth/finish", json=PROFILE)
    assert again.json()["code"] == "SIGNUP_EXPIRED"

    other_way = browser()
    await other_way.social("google", google(new_email()))
    assert (await other_way.go("DELETE", "/api/auth/pending")).status_code == 204
    assert await other_way.pending() is None


async def test_one_user_cannot_reach_another_users_cart_or_order(browser, sessions):
    """M1: every cart and order belongs to one user."""
    asha, ravi = browser(), browser()
    food = PROFILE | {"diet": "nonveg", "city": "Bengaluru", "default_budget": 2000}
    account = {"email": new_email(), "password": "correct horse", **food}
    asha_id = (await asha.go("POST", "/api/auth/signup", json=account)).json()["id"]
    await ravi.social("x", {"data": {"id": uuid.uuid4().hex}})
    ravi_id = (await ravi.go("POST", "/api/auth/finish", json=food)).json()["id"]

    # The cart. There is no address for someone else's: it always comes from the login.
    await asha.go("POST", "/api/cart/items", json={"dish_id": "D0001"})
    assert (await ravi.go("GET", "/api/cart")).json()["items"] == []
    await ravi.go("POST", "/api/cart/items", json={"dish_id": "D0001", "quantity": 3})
    asked = {"user_id": asha_id, "id": asha_id}
    assert (await ravi.go("GET", "/api/cart", params=asked)).json()["items"][0]["quantity"] == 3
    assert (await asha.go("GET", "/api/cart")).json()["items"][0]["quantity"] == 1

    # Her confirmation id, and then her order.
    preview = (await asha.go("POST", "/api/orders/preview", json={})).json()
    order = {"confirmation_id": preview["confirmation_id"]}
    stolen = await ravi.go("POST", "/api/orders", json=order)
    assert stolen.json()["code"] == "CONFIRMATION_INVALID"
    placed = (await asha.go("POST", "/api/orders", json=order)).json()
    path = f"/api/orders/{placed['order_id']}"
    for method, address in (("GET", path), ("GET", f"{path}/events"), ("POST", f"{path}/cancel")):
        refused = await ravi.go(method, address)
        assert (refused.status_code, refused.json()["code"]) == (404, "NOT_FOUND")
        assert (await browser().go(method, address)).status_code == 401
    assert (await ravi.go("GET", "/api/orders")).json() == []
    assert (await asha.go("GET", path)).json()["status"] == "PLACED"

    # And her chat with Genie.
    async with sessions() as session, session.begin():
        chat = await conversations.open_conversation(session, asha_id, None)
    async with sessions() as session:
        with pytest.raises(AppError, match="NOT_FOUND"):
            await conversations.open_conversation(session, ravi_id, chat)
