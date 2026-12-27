"""Users, how they log in, and bearer tokens. Only a hash of each token is stored."""

import asyncio
import hashlib
import secrets
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import areas, catalog, geo, rules
from app.core.errors import AppError
from app.core.providers import PROVIDERS, Person
from app.db.models import Cart, PendingLogin, SocialLogin, Token, User

_hasher = PasswordHasher()
# Each hash takes 64 MB, and a small server has 512. So two at a time, and the rest wait.
_hashing = ThreadPoolExecutor(max_workers=2, thread_name_prefix="argon2")
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))
PENDING_MINUTES = 30  # to fill in the profile after logging in with Google, Facebook or X


async def _slowly[T](work: Callable[..., T], *args) -> T:
    """Argon2 is slow on purpose, so keep it off the event loop."""
    return await asyncio.get_running_loop().run_in_executor(_hashing, work, *args)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create_token(session: AsyncSession, user_id: int, ttl_days: int) -> str:
    token = secrets.token_urlsafe(32)
    session.add(
        Token(
            token_hash=hash_token(token),
            user_id=user_id,
            expires_at=datetime.now(UTC) + timedelta(days=ttl_days),
        )
    )
    return token


async def user_id_for_token(session: AsyncSession, token: str) -> int | None:
    return await session.scalar(
        select(Token.user_id).where(
            Token.token_hash == hash_token(token), Token.expires_at > datetime.now(UTC)
        )
    )


def _area_of(line1: str, line2: str, city: str) -> areas.Area | None:
    """People name their area on either line."""
    return areas.find(f"{line1}, {line2}", city)


async def _point_of(
    session: AsyncSession, line1: str, line2: str, city: str
) -> tuple[float, float]:
    """Where an address is: the area it names, or else the middle of the city."""
    if area := _area_of(line1, line2, city):
        return area.lat, area.lng
    return await catalog.city_centre(session, city)


async def _is_centre(session: AsyncSession, user: User) -> bool:
    lat, lng = await catalog.city_centre(session, user.city)
    return geo.distance_km(user.lat, user.lng, lat, lng) < 0.01  # an average can differ by a hair


async def counted_from(session: AsyncSession, user: User) -> tuple[str | None, bool]:
    """Where delivery times start: the area's name, if the address has one that we know, and
    whether it is the middle of the city instead. Neither: a point given with the profile."""
    area = _area_of(user.address, user.address_line2, user.city)
    if area and (area.lat, area.lng) == (user.lat, user.lng):
        return area.name, False
    return None, await _is_centre(session, user)


async def create_user(
    session: AsyncSession,
    *,
    diet: str,
    city: str,
    name: str = "",
    allergens: list[str] | None = None,
    address: str = "",
    address_line2: str = "",
    pin_code: str | None = None,
    phone: str | None = None,
    default_budget: int | None = None,
) -> User:
    city = geo.canonical_city(city)
    lat, lng = await _point_of(session, address, address_line2, city)
    user = User(
        name=name,
        diet=rules.normalize_diet(diet),
        allergens=allergens or [],
        city=city,
        address=address,
        address_line2=address_line2,
        pin_code=pin_code,
        phone=phone,
        lat=lat,
        lng=lng,
        default_budget=default_budget,
    )
    session.add(user)
    await session.flush()
    return user


async def delete_token(session: AsyncSession, token: str) -> None:
    await session.execute(delete(Token).where(Token.token_hash == hash_token(token)))


async def _email_has_account(session: AsyncSession, email: str) -> bool:
    return await session.scalar(select(User.id).where(User.email == email)) is not None


async def _give_email(session: AsyncSession, user: User, email: str) -> bool:
    """False if someone else took it in the meantime: only the database can tell, for two who sign
    up at the same moment."""
    try:
        async with session.begin_nested():
            user.email = email
    except IntegrityError:
        await session.refresh(user)
        return False
    return True


async def signup(session: AsyncSession, email: str, password: str, **profile) -> User:
    email = email.strip().lower()
    taken = AppError("EMAIL_TAKEN", "That email already has an account. Log in instead.")
    if await _email_has_account(session, email):
        raise taken
    user = await create_user(session, **profile)
    if not await _give_email(session, user, email):
        raise taken
    user.password_hash = await _slowly(_hasher.hash, password)
    await session.flush()
    return user


async def is_test_account(session: AsyncSession, user: User) -> bool:
    """One from POST /api/eval/token: nobody can log in to it."""
    return not (user.email or await providers_of(session, user.id))


def _password_matches(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


async def authenticate(session: AsyncSession, email: str, password: str) -> User:
    user = await session.scalar(select(User).where(User.email == email.strip().lower()))
    # Hash even for unknown emails, and for accounts without a password, so timing doesn't reveal
    # who has an account.
    stored = user.password_hash if user else None
    matches = await _slowly(_password_matches, stored or _DUMMY_HASH, password)
    if user is None or stored is None or not matches:
        raise AppError("BAD_LOGIN", "Wrong email or password.")
    return user


# --- Google, Facebook and X. What counts is the provider's id for someone, not their email. ---


async def user_id_for_social_login(
    session: AsyncSession, provider: str, subject: str
) -> int | None:
    return await session.scalar(
        select(SocialLogin.user_id).where(
            SocialLogin.provider == provider, SocialLogin.subject == subject
        )
    )


async def learn_name(session: AsyncSession, user_id: int, name: str) -> None:
    """For who signed up before we asked for one. A name they gave themselves stays."""
    await session.execute(update(User).where(User.id == user_id, User.name == "").values(name=name))


async def providers_of(session: AsyncSession, user_id: int) -> list[str]:
    found = await session.scalars(
        select(SocialLogin.provider).where(SocialLogin.user_id == user_id)
    )
    return sorted(found)


async def begin_signup(session: AsyncSession, provider: str, person: Person) -> str:
    """Remember who the provider says this is, and return the token to go on with.

    An account that already has this email is never opened just like that: nobody here checks
    emails, so a stranger may have made it with this address. `connect` asks for its password."""
    if person.email:
        user = await session.scalar(select(User).where(User.email == person.email))
        if user and user.password_hash is None:
            other = (await providers_of(session, user.id))[0]
            raise AppError(
                f"USE_{other.upper()}",
                f"That email already has an account. Continue with {PROVIDERS[other].name}.",
            )
    now = datetime.now(UTC)
    await session.execute(delete(PendingLogin).where(PendingLogin.expires_at < now))
    token = secrets.token_urlsafe(32)
    session.add(
        PendingLogin(
            token_hash=hash_token(token),
            provider=provider,
            subject=person.subject,
            email=person.email,
            name=person.name,
            expires_at=now + timedelta(minutes=PENDING_MINUTES),
        )
    )
    return token


async def pending_login(session: AsyncSession, token: str) -> tuple[PendingLogin, bool] | None:
    """Who is signing up, and whether their email already has an account here."""
    pending = await session.get(PendingLogin, hash_token(token))
    if pending is None or pending.expires_at <= datetime.now(UTC):
        return None
    known = pending.email is not None and await _email_has_account(session, pending.email)
    return pending, known


async def forget_pending(session: AsyncSession, token: str) -> None:
    await session.execute(delete(PendingLogin).where(PendingLogin.token_hash == hash_token(token)))


async def _take_pending(session: AsyncSession, token: str | None) -> tuple[str, Person]:
    """Use it up. If a later step fails, the rollback brings it back for another try."""
    taken = await session.execute(
        delete(PendingLogin)
        .where(
            PendingLogin.token_hash == hash_token(token or ""),
            PendingLogin.expires_at > datetime.now(UTC),
        )
        .returning(
            PendingLogin.provider, PendingLogin.subject, PendingLogin.email, PendingLogin.name
        )
    )
    row = taken.one_or_none()
    # The second case: they finished signing up in another tab.
    if row is None or await user_id_for_social_login(session, row.provider, row.subject):
        names = [site.name for site in PROVIDERS.values()]
        raise AppError(
            "SIGNUP_EXPIRED",
            f"That took too long. Continue with {', '.join(names[:-1])} or {names[-1]} again.",
        )
    return row.provider, Person(row.subject, row.email, row.name)


async def finish_signup(session: AsyncSession, token: str | None, **profile) -> User:
    """Create the user, now that we know what they eat. If their email already has an account that
    they can't or won't open, this one goes without: the provider's id is enough to log in."""
    provider, person = await _take_pending(session, token)
    user = await create_user(session, **profile)
    if person.email and not await _email_has_account(session, person.email):
        await _give_email(session, user, person.email)
    session.add(SocialLogin(provider=provider, subject=person.subject, user_id=user.id))
    await session.flush()
    return user


async def connect(session: AsyncSession, token: str | None, password: str) -> User:
    """Let Google, Facebook or X log someone in to the account that has the same email, once they
    have shown with its password that it is theirs."""
    provider, person = await _take_pending(session, token)
    user = await authenticate(session, person.email or "", password)
    user.name = user.name or person.name
    session.add(SocialLogin(provider=provider, subject=person.subject, user_id=user.id))
    await session.flush()
    return user


async def update_profile(session: AsyncSession, user: User, changes: dict) -> User:
    """Apply only the fields given. A new address or city moves the point that delivery times count
    from. A point in the same request wins, and one given earlier stays while the address does."""
    if "diet" in changes:
        user.diet = rules.normalize_diet(changes["diet"])
    city = geo.canonical_city(changes.get("city", user.city))
    line1 = changes.get("address", user.address)
    line2 = changes.get("address_line2", user.address_line2)
    moved = (city, line1, line2) != (user.city, user.address, user.address_line2)
    # At the centre: we didn't know the area when they last saved it. We may now.
    if moved or await _is_centre(session, user):
        user.lat, user.lng = await _point_of(session, line1, line2, city)
    user.city = city
    if "default_budget" in changes and changes["default_budget"] != user.default_budget:
        # A new budget counts at once, also for a cart where the old limit was ignored.
        await session.execute(
            update(Cart)
            .where(Cart.user_id == user.id, Cart.max_total.is_not(None))
            .values(max_total=None, version=Cart.version + 1)
        )
    given = ("name", "allergens", "address", "address_line2", "pin_code", "phone", "lat", "lng")
    for field in (*given, "default_budget"):
        if field in changes:
            setattr(user, field, changes[field])
    await session.flush()
    return user
