"""Alembic runs synchronously; the app uses the same psycopg driver asynchronously."""

from alembic import context
from sqlalchemy import create_engine

from app.config import Settings, normalize_database_url
from app.db.models import Base

# Tests pass their own URL; the command line uses DATABASE_URL.
url = context.config.attributes.get("database_url") or Settings().database_url


def include_name(name, type_, parent_names) -> bool:
    # LangGraph creates and migrates its own checkpoint tables.
    return type_ != "table" or not name.startswith("checkpoint")


engine = create_engine(normalize_database_url(url))
with engine.connect() as connection:
    context.configure(
        connection=connection, target_metadata=Base.metadata, include_name=include_name
    )
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
