"""Sign up, log in, profile, MCP tokens and the eval test token."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import COOKIE, Config, Db, RateLimit, UserId, request_token, set_cookie
from app.config import Settings
from app.core import auth, memory
from app.core.contact import check_first_line, check_line, check_phone, check_pin_code
from app.core.names import check_name
from app.core.schemas import AllergenList, Rupees
from app.db.models import User
from app.db.session import read_only

router = APIRouter(prefix="/api")

Email = Annotated[str, Field(pattern=r"^\s*[^@\s]+@[^@\s]+\.[^@\s]+\s*$", max_length=254)]
Name = Annotated[str, Field(max_length=200), AfterValidator(check_name)]
City = Annotated[str, Field(max_length=40)]
AddressLine1 = Annotated[str, AfterValidator(check_first_line)]
AddressLine2 = Annotated[str, AfterValidator(check_line)]  # may be empty
PinCode = Annotated[str, AfterValidator(check_pin_code)]
Phone = Annotated[str, AfterValidator(check_phone)]


class Credentials(BaseModel):
    email: Email
    password: str = Field(min_length=8, max_length=128)


class NewProfile(BaseModel):
    """What a new user is asked. The web app also insists on a pin code and a phone number. They
    aren't in the brief, so a script may leave them out."""

    name: Name
    diet: str
    city: City
    allergens: AllergenList = []
    address: AddressLine1
    address_line2: AddressLine2 = ""
    pin_code: PinCode | None = None
    phone: Phone | None = None
    default_budget: Rupees


class Signup(Credentials, NewProfile):
    pass


class ProfileChanges(BaseModel):
    """Only what is given changes. Nothing can be taken away with null."""

    name: Name | None = None
    diet: str | None = None
    city: City | None = None
    allergens: AllergenList | None = None
    address: AddressLine1 | None = None
    address_line2: AddressLine2 | None = None  # "" takes it away
    pin_code: PinCode | None = None
    phone: Phone | None = None
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)
    default_budget: Rupees | None = None


class Profile(BaseModel):
    id: int
    name: str
    email: str | None
    providers: list[str]  # "google", "facebook" or "x", if they log in with it
    diet: str
    allergens: list[str]
    city: str
    address: str  # the first line
    address_line2: str
    pin_code: str | None
    phone: str | None  # 10 digits, without +91
    lat: float
    lng: float
    # What delivery times count from. Neither: a lat and lng that were given.
    area: str | None  # "Koramangala", if the address names an area that we know
    from_centre: bool  # the middle of the city
    default_budget: int | None


class MemoryOut(BaseModel):
    """Something Genie remembers from the chat."""

    id: int
    text: str  # "You like paneer"


class EvalProfile(BaseModel):
    """The body the brief's test harness sends."""

    diet: str
    city: City
    allergens: AllergenList = []
    budget: Rupees | None = None


class TokenOut(BaseModel):
    token: str


async def profile_of(session: AsyncSession, user: User) -> Profile:
    area, from_centre = await auth.counted_from(session, user)
    known = {name: getattr(user, name) for name in Profile.model_fields if hasattr(user, name)}
    return Profile(
        **known,
        providers=await auth.providers_of(session, user.id),
        area=area,
        from_centre=from_centre,
    )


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


per_email = RateLimit(10)


@router.post("/auth/login", dependencies=[Depends(RateLimit(10))])
async def login(
    body: Credentials, request: Request, response: Response, sessions: Db, settings: Config
) -> Profile:
    # Whoever guesses a password can make up a new address each time, but not another email.
    per_email.count(request, body.email.strip().lower())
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
    changes = body.model_dump(exclude_none=True)
    async with sessions() as session, session.begin():
        user = await session.get_one(User, user_id)
        await auth.update_profile(session, user, changes)
        return await profile_of(session, user)


@router.get("/memories")
async def get_memories(user_id: UserId, sessions: Db) -> list[MemoryOut]:
    async with read_only(sessions) as session:
        known = await memory.load(session, user_id)
    return [
        MemoryOut(id=each.id, text=memory.as_sentence([memory.fact_of(each)])) for each in known
    ]


@router.delete("/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: int, user_id: UserId, sessions: Db) -> None:
    """Someone else's memory stays, and the answer doesn't tell that there is one."""
    async with sessions() as session, session.begin():
        await memory.forget(session, user_id, memory_id)


@router.delete("/memories", status_code=204)
async def delete_memories(user_id: UserId, sessions: Db) -> None:
    async with sessions() as session, session.begin():
        await memory.forget(session, user_id)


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
