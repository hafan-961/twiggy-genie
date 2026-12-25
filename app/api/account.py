"""Sign up, log in, profile, MCP tokens and the eval test token."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import COOKIE, Config, Db, RateLimit, UserId, request_token, set_cookie
from app.config import Settings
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


class NewProfile(BaseModel):
    """What a new user is asked. Only what they eat and their city are required."""

    diet: str
    city: City
    allergens: AllergenList = []
    address: Address = ""
    default_budget: Rupees | None = None


class Signup(Credentials, NewProfile):
    pass


class ProfileChanges(BaseModel):
    diet: str | None = None
    city: City | None = None
    allergens: AllergenList | None = None
    address: Address | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    default_budget: Rupees | None = None


class Profile(BaseModel):
    id: int
    email: str | None
    providers: list[str]  # "google", "facebook" or "x", if they log in with it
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


async def profile_of(session: AsyncSession, user: User) -> Profile:
    fields = {name: getattr(user, name) for name in Profile.model_fields if name != "providers"}
    return Profile(**fields, providers=await auth.providers_of(session, user.id))


async def log_in(
    session: AsyncSession, user_id: int, response: Response, settings: Settings
) -> None:
    token = await auth.create_token(session, user_id, settings.token_ttl_days)
    set_cookie(response, COOKIE, token, settings, max_age=settings.token_ttl_days * 86400)


@router.post("/auth/signup", status_code=201, dependencies=[Depends(RateLimit(10))])
async def signup(body: Signup, response: Response, sessions: Db, settings: Config) -> Profile:
    async with sessions() as session, session.begin():
        user = await auth.signup(session, **body.model_dump())
        await log_in(session, user.id, response, settings)
        return await profile_of(session, user)


@router.post("/auth/login", dependencies=[Depends(RateLimit(10))])
async def login(body: Credentials, response: Response, sessions: Db, settings: Config) -> Profile:
    async with sessions() as session, session.begin():
        user = await auth.authenticate(session, body.email, body.password)
        await log_in(session, user.id, response, settings)
        return await profile_of(session, user)


@router.post("/auth/logout", status_code=204)
async def logout(request: Request, response: Response, sessions: Db) -> None:
    if token := request_token(request):
        async with sessions() as session, session.begin():
            await auth.delete_token(session, token)
    response.delete_cookie(COOKIE)


@router.get("/profile")
async def get_profile(user_id: UserId, sessions: Db) -> Profile:
    async with read_only(sessions) as session:
        return await profile_of(session, await session.get_one(User, user_id))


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
        return await profile_of(session, user)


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
