"""Shared request dependencies: settings, database, signed-in user, rate limits."""

import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, Request, Response

from app.config import Settings
from app.core import auth
from app.core.errors import AppError
from app.db.session import Sessions, read_only

COOKIE = "twiggy_session"


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_sessions(request: Request) -> Sessions:
    return request.app.state.sessions


Config = Annotated[Settings, Depends(get_settings)]
Db = Annotated[Sessions, Depends(get_sessions)]


def request_token(request: Request) -> str | None:
    """A bearer header (API clients) or the httpOnly cookie (the web app)."""
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and value:
        return value.strip()
    return request.cookies.get(COOKIE)


def set_cookie(
    response: Response, name: str, value: str, settings: Settings, *, max_age: int, path: str = "/"
) -> None:
    """One that scripts can't read and other sites can't send along."""
    response.set_cookie(
        name,
        value,
        max_age=max_age,
        path=path,
        httponly=True,
        samesite="lax",
        secure=settings.public_url.startswith("https"),
    )


async def current_user_id(request: Request, sessions: Db) -> int:
    if token := request_token(request):
        async with read_only(sessions) as session:
            if user_id := await auth.user_id_for_token(session, token):
                return user_id
    raise AppError("UNAUTHORIZED", "Log in, or send a valid bearer token.")


UserId = Annotated[int, Depends(current_user_id)]


class RateLimit:
    """At most `limit` calls per client address per minute, kept in memory."""

    def __init__(self, limit: int):
        self.limit = limit

    def __call__(self, request: Request) -> None:
        self.count(request, request.client.host if request.client else "")

    def count(self, request: Request, who: str) -> None:
        calls = request.app.state.rate_limits
        key = (id(self), who)
        recent = calls.setdefault(key, deque())
        now = time.monotonic()
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if len(recent) >= self.limit:
            raise AppError("RATE_LIMITED", "Too many requests. Try again in a minute.")
        recent.append(now)


def new_rate_limit_store() -> dict:
    return defaultdict(deque)
