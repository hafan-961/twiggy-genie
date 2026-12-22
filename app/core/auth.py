"""Users and bearer tokens. Only a hash of each token is stored."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import catalog, geo, rules
from app.db.models import Token, User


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
