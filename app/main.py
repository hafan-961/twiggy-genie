"""The single service: REST API, /mcp, the Genie chat and the web app.

Run: uv run uvicorn app.main:app --port 8010
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from app.agent.fallback import build_model
from app.agent.genie import Genie
from app.agent.llm import Model
from app.api import account, chat, groups, moment, shop, social, voice
from app.api.deps import new_rate_limit_store
from app.config import Settings
from app.core.errors import AppError
from app.db.session import create_engine_and_sessions
from app.mcp_server.server import build_mcp
from app.voice import Voice
from app.weather import WeatherNow

# HTTP status for each error code; rule refusals not listed here are 409 Conflict.
STATUS = {
    "UNAUTHORIZED": 401,
    "BAD_LOGIN": 401,
    "NOT_FOUND": 404,
    "GROUP_ENDED": 410,
    "GROUP_PLACED": 410,
    "INVALID_INPUT": 422,
    "UNKNOWN_CITY": 422,
    "RATE_LIMITED": 429,
    "GENIE_UNAVAILABLE": 503,
    "VOICE_UNAVAILABLE": 503,
}

# Built by `npm run build` in frontend/.
WEB = Path(__file__).resolve().parent.parent / "frontend" / "dist"


async def app_error_response(_: Request, error: AppError) -> JSONResponse:
    return JSONResponse(
        {"code": error.code, "message": error.message}, status_code=STATUS.get(error.code, 409)
    )


async def invalid_response(_: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's own answer, without what was typed: that can be a password or a phone number."""
    kept = ("type", "loc", "msg")
    detail = [{key: each[key] for key in kept} for each in error.errors()]
    return JSONResponse({"detail": jsonable_encoder(detail)}, status_code=422)


def create_app(
    settings: Settings | None = None,
    model: Model | None = None,
    login_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    """Tests pass a scripted model, and a stand-in for Google, Facebook and X."""
    settings = settings or Settings()
    engine, sessions = create_engine_and_sessions(settings.database_url)
    mcp = build_mcp(settings, sessions)
    mcp_app = mcp.streamable_http_app()
    model = model or build_model(settings)
    genie = Genie(model, mcp_app, settings.database_url) if model else None

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        app.state.weather.look()  # so that the first visitor finds it
        async with mcp.session_manager.run():
            yield
            if genie:
                await genie.close()
            await app.state.voice.close()
            await app.state.weather.close()
        await engine.dispose()

    app = FastAPI(title="Twiggy", lifespan=lifespan)
    app.state.settings = settings
    app.state.sessions = sessions
    app.state.genie = genie
    app.state.login_transport = login_transport
    app.state.voice = Voice(settings)
    app.state.weather = WeatherNow(settings.weather)
    app.state.clock = lambda: datetime.now(UTC)  # for the time of day. Tests set their own
    app.state.rate_limits = new_rate_limit_store()
    app.add_exception_handler(AppError, app_error_response)
    app.add_exception_handler(RequestValidationError, invalid_response)
    app.include_router(account.router)
    app.include_router(social.router)
    app.include_router(shop.router)
    app.include_router(groups.router)
    app.include_router(chat.router)
    app.include_router(voice.router)
    app.include_router(moment.router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    # A single route (not a mount) keeps the path exactly /mcp.
    app.router.routes.append(Route("/mcp", endpoint=mcp_app))
    if WEB.is_dir():  # last, so it only catches what nothing else did
        app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
    return app


app = create_app()
