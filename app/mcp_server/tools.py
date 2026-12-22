"""MCP tools. Each is a thin wrapper that calls app/core for the signed-in user."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp import FastMCP
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core import catalog, rules
from app.core.schemas import MenuResult
from app.db.models import Cart, User
from app.db.session import Sessions


def register_tools(mcp: FastMCP, settings: Settings, sessions: Sessions) -> None:
    @asynccontextmanager
    async def signed_in() -> AsyncIterator[tuple[AsyncSession, rules.Diner]]:
        """One transaction, plus the limits of the user who owns the bearer token."""
        token = get_access_token()
        assert token is not None, "the SDK rejects requests without a valid token"
        async with sessions() as session, session.begin():
            user = await session.get_one(User, int(token.client_id))
            extra = await session.scalar(
                select(Cart.extra_allergens).where(Cart.user_id == user.id)
            )
            yield session, catalog.diner_for(user, extra or [])

    @mcp.tool()
    async def get_menu(restaurant_id: str) -> MenuResult:
        """Show a restaurant's menu. Dishes that break your diet or allergies are left out."""
        async with signed_in() as (session, diner):
            return await catalog.get_menu(
                session, diner, restaurant_id, enforce_hours=settings.enforce_hours
            )
