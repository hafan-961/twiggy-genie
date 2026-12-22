from sqlalchemy import func, select

from app.db.models import Dish, Restaurant
from app.db.seed import seed


async def _count(session, model, *where):
    return await session.scalar(select(func.count()).select_from(model).where(*where))


async def test_dataset_is_loaded_with_its_ids(session):
    assert await _count(session, Restaurant) == 120
    assert await _count(session, Dish) == 3000
    assert await _count(session, Restaurant, Restaurant.is_open.is_(False)) == 9
    assert (await session.get(Restaurant, "R001")).city == "Bengaluru"
    assert (await session.get(Dish, "D0001")).restaurant_id == "R001"


async def test_seeding_twice_adds_nothing(sessions):
    await seed(sessions)
    async with sessions() as session:
        assert await _count(session, Restaurant) == 120
        assert await _count(session, Dish) == 3000
