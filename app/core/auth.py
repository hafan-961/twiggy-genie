"""Users and bearer tokens. Only a hash of each token is stored."""

import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import catalog, geo, rules
from app.core.errors import AppError
from app.db.models import Cart, Token, User

_hasher = PasswordHasher()
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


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


async def create_user(
    session: AsyncSession,
    *,
    diet: str,
    city: str,
    allergens: list[str] | None = None,
    default_budget: int | None = None,
) -> User:
    city = geo.canonical_city(city)
    lat, lng = await catalog.city_centre(session, city)
    user = User(
        diet=rules.normalize_diet(diet),
        allergens=allergens or [],
        city=city,
        lat=lat,
        lng=lng,
        default_budget=default_budget,
    )
    session.add(user)
    await session.flush()
    return user


async def delete_token(session: AsyncSession, token: str) -> None:
    await session.execute(delete(Token).where(Token.token_hash == hash_token(token)))


async def signup(session: AsyncSession, email: str, password: str, **profile) -> User:
    email = email.strip().lower()
    if await session.scalar(select(User.id).where(User.email == email)):
        raise AppError("EMAIL_TAKEN", "That email already has an account. Log in instead.")
    user = await create_user(session, **profile)
    user.email = email
    # Argon2 is deliberately slow, so keep it off the event loop.
    user.password_hash = await asyncio.to_thread(_hasher.hash, password)
    await session.flush()
    return user


def _password_matches(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except VerifyMismatchError:
        return False


async def authenticate(session: AsyncSession, email: str, password: str) -> User:
    user = await session.scalar(select(User).where(User.email == email.strip().lower()))
    # Hash even for unknown emails, so timing doesn't reveal who has an account.
    stored = user.password_hash if user else _DUMMY_HASH
    matches = await asyncio.to_thread(_password_matches, stored, password)
    if user is None or not matches:
        raise AppError("BAD_LOGIN", "Wrong email or password.")
    return user


async def update_profile(session: AsyncSession, user: User, changes: dict) -> User:
    """Apply only the fields given. Moving city resets the address point to its centre."""
    if "diet" in changes:
        user.diet = rules.normalize_diet(changes["diet"])
    if "city" in changes:
        city = geo.canonical_city(changes["city"])
        if city != user.city:
            user.city = city
            user.lat, user.lng = await catalog.city_centre(session, city)
    if "default_budget" in changes and changes["default_budget"] != user.default_budget:
        # A new budget counts at once, also for a cart where the old limit was ignored.
        await session.execute(
            update(Cart)
            .where(Cart.user_id == user.id, Cart.max_total.is_not(None))
            .values(max_total=None, version=Cart.version + 1)
        )
    for field in ("allergens", "address", "lat", "lng", "default_budget"):
        if field in changes:
            setattr(user, field, changes[field])
    await session.flush()
    return user
