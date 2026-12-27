"""Which moment it is for someone, and the dishes for it on the start screen."""

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, FastAPI, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import remembering
from app.api.deps import Config, Db, UserId
from app.core import auth, catalog, memory, orders, rules
from app.core import moment as moments
from app.core.moment import Moment, Time, Weather
from app.core.schemas import AllergenList, DishAtPlace
from app.db.models import User
from app.db.session import read_only

router = APIRouter(prefix="/api")


class SetMoment(BaseModel):
    """For the evals: what to take for the time and the weather. Only counts for test accounts."""

    time: Time
    weather: Weather | None = None


class ForNow(BaseModel):
    title: str | None = None  # "It's raining in Mumbai". None: nothing special to show
    dish_ids: list[str] = []  # the best one first, each another kind of dish
    until: datetime | None = None  # after that the title may no longer be true


async def moment_for(
    app: FastAPI, session: AsyncSession, user: User, given: SetMoment | None = None
) -> Moment | None:
    """None for the accounts of POST /api/eval/token, so that a test has the same result at any
    hour. A test that is about the moment gives one."""
    if await auth.is_test_account(session, user):
        return Moment(given.time, given.weather, user.city) if given else None
    now: datetime = app.state.clock()
    return Moment(moments.time_of(now), app.state.weather.of(user.city), user.city)


@router.get("/moment")
async def for_now(
    request: Request,
    user_id: UserId,
    sessions: Db,
    settings: Config,
    exclude_allergens: Annotated[AllergenList, Query(default_factory=list)],
) -> ForNow:
    """A row of dishes for the time of day or the weather, of those they can have right now."""
    async with read_only(sessions) as session:
        user = await session.get_one(User, user_id)
        moment = await moment_for(request.app, session, user)
        if not moment:
            return ForNow()
        diner = await catalog.load_diner(session, user_id, exclude_allergens)
        dishes = await catalog.dishes(session, diner, enforce_hours=settings.enforce_hours)
        known = memory.Memories(sessions, user_id, await memory.load(session, user_id))
        habits = await orders.often_ordered(session, user_id)

    likes = {dish.id: remembering.liking(known.facts, dish.model_dump()) for dish in dishes}
    diet = known.diet or diner.diet  # they may have told Genie, and not the profile

    def rank(dish: DishAtPlace) -> tuple[tuple, tuple]:
        habit = rules.dish_kind(dish.name) in habits
        return (-likes[dish.id], not habit), (-dish.rating, dish.price, dish.id)

    fine = [
        dish
        for dish in dishes
        if likes[dish.id] >= 0 and rules.diet_allows(diet, dish.veg_type, dish.jain_friendly)
    ]
    occasion, chosen = moments.row(fine, moment, lambda dish: dish.name, rank)
    if not occasion:
        return ForNow()
    now = request.app.state.clock()
    until = moments.next_time(now)
    if occasion == moment.weather:
        left = timedelta(seconds=request.app.state.weather.seconds_left(user.city))
        until = min(until, now + left)
    title = moments.title(occasion, moment.city)
    return ForNow(title=title, dish_ids=[dish.id for dish in chosen], until=until)
