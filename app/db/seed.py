"""Load the dataset. Safe to run again: existing rows are updated.

Usage: uv run python -m app.db.seed
"""

import asyncio
import json
from pathlib import Path

from sqlalchemy.dialects.postgresql import insert

from app.config import Settings
from app.db.models import Dish, Restaurant
from app.db.session import Sessions, create_engine_and_sessions

DATA_DIR = Path(__file__).resolve().parents[2] / "data" / "twiggy_genie_v1"


async def seed(sessions: Sessions, data_dir: Path = DATA_DIR) -> tuple[int, int]:
    counts = []
    async with sessions() as session, session.begin():
        for model, filename in ((Restaurant, "restaurants.json"), (Dish, "dishes.json")):
            rows = json.loads((data_dir / filename).read_text(encoding="utf-8"))
            statement = insert(model)
            updates = {
                column.name: statement.excluded[column.name]
                for column in model.__table__.columns
                if not column.primary_key
            }
            await session.execute(
                statement.on_conflict_do_update(index_elements=["id"], set_=updates), rows
            )
            counts.append(len(rows))
    return counts[0], counts[1]


async def main() -> None:
    engine, sessions = create_engine_and_sessions(Settings().database_url)
    try:
        restaurants, dishes = await seed(sessions)
    finally:
        await engine.dispose()
    print(f"Seeded {restaurants} restaurants and {dishes} dishes.")


if __name__ == "__main__":
    asyncio.run(main())
