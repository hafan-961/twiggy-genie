"""Database fixtures. Start the database first: ./scripts/dev_db.sh start"""

import os
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text

from app.db.seed import seed
from app.db.session import create_engine_and_sessions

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
