"""Database fixtures. Start the database first: ./scripts/dev_db.sh start"""

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

os.environ["WEATHER"] = "false"  # no test may depend on it, or on the network

from app.config import Settings
from app.core import auth
from app.db.models import Cart
from app.db.seed import seed
from app.db.session import create_engine_and_sessions
from app.main import create_app
from tests import fake_providers

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://twiggy@127.0.0.1:5433/twiggy_test"
)


def _rebuild_schema(url: str) -> None:
    # This deletes everything, so refuse anything that isn't clearly a test database.
    if not urlsplit(url).path.endswith("_test"):
        pytest.exit("TEST_DATABASE_URL must point to a database whose name ends in _test")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    engine.dispose()
    config = Config("alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")


@pytest_asyncio.fixture(scope="session")
async def sessions():
    """A freshly migrated and seeded database."""
    _rebuild_schema(TEST_DATABASE_URL)
    engine, factory = create_engine_and_sessions(TEST_DATABASE_URL)
    await seed(factory)
    yield factory
    await engine.dispose()


@pytest_asyncio.fixture
async def session(sessions):
    async with sessions() as db:
        yield db


@pytest.fixture(scope="session")
def app(sessions):
    settings = Settings(
        enforce_hours=False,  # or the tests would depend on the time of day
        _env_file=None,
        database_url=TEST_DATABASE_URL,
        public_url="https://twiggy.example.com",
        **fake_providers.KEYS,
    )
    return create_app(settings, login_transport=fake_providers.TRANSPORT)


@asynccontextmanager
async def running(app) -> AsyncIterator[str]:
    """The real app on a real port. Gives its address."""
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        assert not task.done(), "server failed to start"
        await asyncio.sleep(0.02)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    await task


@pytest_asyncio.fixture(scope="session")
async def server_url(app):
    async with running(app) as url:
        yield url


@pytest.fixture
def url(server_url):
    return f"{server_url}/mcp"


@pytest.fixture
def new_token(sessions):
    async def make(ttl_days=1, extra_allergens=None, **profile):
        async with sessions() as session, session.begin():
            user = await auth.create_user(
                session, **{"diet": "nonveg", "city": "Bengaluru", **profile}
            )
            if extra_allergens:
                session.add(Cart(user_id=user.id, extra_allergens=extra_allergens))
            return await auth.create_token(session, user.id, ttl_days)

    return make
