"""The single service: REST API (day 2), /mcp, and later the web app.

Run: uv run uvicorn app.main:app --port 8010
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.routing import Route

from app.config import Settings
from app.db.session import create_engine_and_sessions
from app.mcp_server.server import build_mcp


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine, sessions = create_engine_and_sessions(settings.database_url)
    mcp = build_mcp(settings, sessions)
    mcp_app = mcp.streamable_http_app()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            yield
        await engine.dispose()

    app = FastAPI(title="Twiggy", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    # A single route (not a mount) keeps the path exactly /mcp.
    app.router.routes.append(Route("/mcp", endpoint=mcp_app))
    return app


app = create_app()
