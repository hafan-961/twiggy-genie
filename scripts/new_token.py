"""Create a test user and print an MCP token for it (local use).

Usage: uv run python -m scripts.new_token --diet veg --city Bengaluru --allergens peanut
"""

import argparse
import asyncio

from app.config import Settings
from app.core import auth
from app.db.session import create_engine_and_sessions


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="")
    parser.add_argument("--diet", default="nonveg")
    parser.add_argument("--city", default="Bengaluru")
    parser.add_argument("--allergens", nargs="*", default=[])
    parser.add_argument("--budget", type=int)
    args = parser.parse_args()

    settings = Settings()
    engine, sessions = create_engine_and_sessions(settings.database_url)
    async with sessions() as session, session.begin():
        user = await auth.create_user(
            session,
            name=args.name,
            diet=args.diet,
            city=args.city,
            allergens=args.allergens,
            default_budget=args.budget,
        )
        token = await auth.create_token(session, user.id, settings.token_ttl_days)
    await engine.dispose()
    print(token)


if __name__ == "__main__":
    asyncio.run(main())
