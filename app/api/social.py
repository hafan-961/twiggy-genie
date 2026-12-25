"""Logging in with Google, Facebook or X.

`start` sends the browser to the provider, which sends it back to `callback`. Someone we know is
logged in there. Someone new is asked for their profile first: `finish` makes the account. If their
email already has an account, `connect` takes its password and adds the new way to log in.
"""

import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.account import NewProfile, Profile, log_in, profile_of
from app.api.deps import Config, Db, RateLimit, set_cookie
from app.core import auth
from app.core.errors import AppError
from app.core.providers import PROVIDERS, login_url, who_is
from app.db.session import read_only

router = APIRouter(prefix="/api/auth")

ProviderId = Literal["google", "facebook", "x"]
STATE = "twiggy_login"  # what we sent along to the provider, to compare when they come back
PENDING = "twiggy_signup"  # someone who still has to fill in their profile
PATH = "/api/auth"  # the only requests that need these two
PendingToken = Annotated[str | None, Cookie(alias=PENDING)]
login_limit = RateLimit(20)


class Pending(BaseModel):
    provider: ProviderId
    email: str | None
    name: str
    has_account: bool  # this email does, so its password can connect the two


class Options(BaseModel):
    providers: list[ProviderId]  # those this server has keys for
    pending: Pending | None


class Password(BaseModel):
    password: str = Field(min_length=1, max_length=128)


def _callback(provider: str, settings: Config) -> str:
    return f"{settings.public_url.rstrip('/')}{PATH}/{provider}/callback"


def _keys(provider: str, settings: Config) -> tuple[str, str]:
    if keys := settings.login_keys(provider):
        return keys
    raise AppError("LOGIN_FAILED", f"Logging in with {PROVIDERS[provider].name} isn't set up.")


def _back(error: AppError | None = None) -> RedirectResponse:
    """To the web app, which says what went wrong. These are pages, so JSON would be no use."""
    where = f"/?login={error.code.lower()}" if error else "/"
    return RedirectResponse(where, status_code=303)


@router.get("/options")
async def options(sessions: Db, settings: Config, token: PendingToken = None) -> Options:
    """What the login page has to show."""
    pending = None
    if token:
        async with read_only(sessions) as session:
            if found := await auth.pending_login(session, token):
                who, known = found
                pending = Pending(
                    provider=who.provider, email=who.email, name=who.name, has_account=known
                )
    return Options(providers=[p for p in PROVIDERS if settings.login_keys(p)], pending=pending)


@router.get("/{provider}/start")
async def start(provider: ProviderId, request: Request, settings: Config) -> RedirectResponse:
    try:
        login_limit(request)
        client_id, _ = _keys(provider, settings)
    except AppError as error:
        return _back(error)
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    url = login_url(
        provider,
        client_id,
        redirect_uri=_callback(provider, settings),
        state=state,
        verifier=verifier,
    )
    response = RedirectResponse(url, status_code=303)
    set_cookie(response, STATE, f"{provider}.{state}.{verifier}", settings, max_age=600, path=PATH)
    return response


@router.get("/{provider}/callback")
async def callback(
    provider: ProviderId,
    request: Request,
    sessions: Db,
    settings: Config,
    code: str = "",
    state: str = "",
    error: str = "",
) -> RedirectResponse:
    try:
        login_limit(request)
        response = await _come_back(provider, request, sessions, settings, code, state, error)
    except AppError as refused:
        response = _back(refused)
    response.delete_cookie(STATE, path=PATH)
    return response


async def _come_back(
    provider: str,
    request: Request,
    sessions: Db,
    settings: Config,
    code: str,
    state: str,
    error: str,
) -> RedirectResponse:
    # Only the browser that started has this cookie. Otherwise someone could log you in to their
    # account with a link, and see what you order there.
    sent_to, _, rest = request.cookies.get(STATE, "").partition(".")
    expected, _, verifier = rest.partition(".")
    if sent_to != provider or not secrets.compare_digest(expected.encode(), state.encode()):
        raise AppError("LOGIN_FAILED", "That login didn't start in this browser. Try again.")
    if error or not code:
        denied = error in ("access_denied", "user_cancelled_login")
        raise AppError("LOGIN_CANCELLED" if denied else "LOGIN_FAILED", "Nothing was changed.")
    person = await who_is(
        provider,
        _keys(provider, settings),
        code=code,
        verifier=verifier,
        redirect_uri=_callback(provider, settings),
        transport=request.app.state.login_transport,
    )
    response = _back()
    async with sessions() as session, session.begin():
        if user_id := await auth.user_id_for_social_login(session, provider, person.subject):
            await auth.learn_name(session, user_id, person.name)
            await log_in(session, user_id, response, settings)
        else:
            token = await auth.begin_signup(session, provider, person)
            set_cookie(
                response, PENDING, token, settings, max_age=auth.PENDING_MINUTES * 60, path=PATH
            )
    return response


@router.post("/finish", status_code=201, dependencies=[Depends(RateLimit(10))])
async def finish(
    body: NewProfile, response: Response, sessions: Db, settings: Config, token: PendingToken = None
) -> Profile:
    async with sessions() as session, session.begin():
        user = await auth.finish_signup(session, token, **body.model_dump())
        await log_in(session, user.id, response, settings)
        response.delete_cookie(PENDING, path=PATH)
        return await profile_of(session, user)


@router.post("/connect", dependencies=[Depends(RateLimit(10))])
async def connect(
    body: Password, response: Response, sessions: Db, settings: Config, token: PendingToken = None
) -> Profile:
    async with sessions() as session, session.begin():
        user = await auth.connect(session, token, body.password)
        await log_in(session, user.id, response, settings)
        response.delete_cookie(PENDING, path=PATH)
        return await profile_of(session, user)


@router.delete("/pending", status_code=204)
async def forget(response: Response, sessions: Db, token: PendingToken = None) -> None:
    """They would rather log in another way."""
    if token:
        async with sessions() as session, session.begin():
            await auth.forget_pending(session, token)
    response.delete_cookie(PENDING, path=PATH)
