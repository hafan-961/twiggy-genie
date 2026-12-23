"""Sign up, log in, profile, MCP tokens and the eval test token."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import COOKIE, Config, Db, RateLimit, UserId, request_token
from app.core import auth
from app.core.schemas import AllergenList, Rupees
from app.db.models import User
from app.db.session import read_only

router = APIRouter(prefix="/api")

Email = Annotated[str, Field(pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$", max_length=254)]
City = Annotated[str, Field(max_length=40)]
Address = Annotated[str, Field(max_length=300)]


class Credentials(BaseModel):
    email: Email
    password: str = Field(min_length=8, max_length=128)


class Signup(Credentials):
    diet: str
    city: City
    allergens: AllergenList = []
    address: Address = ""
    default_budget: Rupees | None = None


class ProfileChanges(BaseModel):
    diet: str | None = None
    city: City | None = None
    allergens: AllergenList | None = None
    address: Address | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    default_budget: Rupees | None = None


class Profile(BaseModel):
    email: str | None
    diet: str
    allergens: list[str]
    city: str
    address: str
    lat: float
    lng: float
    default_budget: int | None


class EvalProfile(BaseModel):
    """The body the brief's test harness sends."""

    diet: str
    city: City
    allergens: AllergenList = []
    budget: Rupees | None = None


class TokenOut(BaseModel):
    token: str


def _profile(user: User) -> Profile:
    return Profile.model_validate(user, from_attributes=True)


def _set_cookie(response: Response, token: str, settings: Config) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=settings.token_ttl_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.public_url.startswith("https"),
    )


@router.post("/auth/signup", status_code=201, dependencies=[Depends(RateLimit(10))])
async def signup(body: Signup, response: Response, sessions: Db, settings: Config) -> Profile:
    async with sessions() as session, session.begin():
        user = await auth.signup(
            session,
            body.email,
            body.password,
            diet=body.diet,
            city=body.city,
            allergens=body.allergens,
            default_budget=body.default_budget,
        )
        user.address = body.address
        token = await auth.create_token(session, user.id, settings.token_ttl_days)
    _set_cookie(response, token, settings)
    return _profile(user)


@router.post("/auth/login", dependencies=[Depends(RateLimit(10))])
async def login(body: Credentials, response: Response, sessions: Db, settings: Config) -> Profile:
    async with sessions() as session, session.begin():
        user = await auth.authenticate(session, body.email, body.password)
        token = await auth.create_token(session, user.id, settings.token_ttl_days)
    _set_cookie(response, token, settings)
    return _profile(user)


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, response: Response, sessions: Db) -> None:
    if token := request_token(request):
        async with sessions() as session, session.begin():
            await auth.delete_token(session, token)
    response.delete_cookie(COOKIE)


@router.get("/profile")
async def get_profile(user_id: UserId, sessions: Db) -> Profile:
    async with read_only(sessions) as session:
        return _profile(await session.get_one(User, user_id))


@router.patch("/profile")
async def patch_profile(body: ProfileChanges, user_id: UserId, sessions: Db) -> Profile:
    # Only default_budget may be cleared with null.
    changes = {
        key: value
        for key, value in body.model_dump(exclude_unset=True).items()
        if value is not None or key == "default_budget"
    }
    async with sessions() as session, session.begin():
        user = await session.get_one(User, user_id)
        await auth.update_profile(session, user, changes)
    return _profile(user)


@router.post("/tokens", status_code=201)
async def new_mcp_token(user_id: UserId, sessions: Db, settings: Config) -> TokenOut:
    """A bearer token to paste into Claude Desktop, Cursor or MCP Inspector."""
    async with sessions() as session, session.begin():
        return TokenOut(token=await auth.create_token(session, user_id, settings.token_ttl_days))


@router.post("/eval/token", dependencies=[Depends(RateLimit(120))])
async def eval_token(body: EvalProfile, sessions: Db, settings: Config) -> TokenOut:
    """Required by the brief: a fresh user with this profile. Open by design."""
    async with sessions() as session, session.begin():
        user = await auth.create_user(
            session,
            diet=body.diet,
            city=body.city,
            allergens=body.allergens,
            default_budget=body.budget,
        )
        return TokenOut(token=await auth.create_token(session, user.id, settings.token_ttl_days))
