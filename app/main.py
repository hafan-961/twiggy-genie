"""The single service: REST API, /mcp, and later the web app.

Run: uv run uvicorn app.main:app --port 8010
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.routing import Route

from app.api import account, shop
from app.api.deps import new_rate_limit_store
from app.config import Settings
from app.core.errors import AppError
from app.db.session import create_engine_and_sessions
from app.mcp_server.server import build_mcp

# HTTP status for each error code; rule refusals not listed here are 409 Conflict.
STATUS = {
    "UNAUTHORIZED": 401,
    "BAD_LOGIN": 401,
    "NOT_FOUND": 404,
    "INVALID_INPUT": 422,
    "UNKNOWN_CITY": 422,
    "RATE_LIMITED": 429,
}


async def app_error_response(_: Request, error: AppError) -> JSONResponse:
    return JSONResponse(
        {"code": error.code, "message": error.message}, status_code=STATUS.get(error.code, 409)
    )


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
    app.state.settings = settings
    app.state.sessions = sessions
    app.state.rate_limits = new_rate_limit_store()
    app.add_exception_handler(AppError, app_error_response)
    app.include_router(account.router)
    app.include_router(shop.router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    # A single route (not a mount) keeps the path exactly /mcp.
    app.router.routes.append(Route("/mcp", endpoint=mcp_app))
    return app


app = create_app()
