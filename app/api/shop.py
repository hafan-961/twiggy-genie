"""Commerce API: restaurants, menus, cart and orders. All rules live in app/core."""

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.deps import Config, Db, RateLimit, UserId
from app.api.sse import event_stream
from app.core import cart, catalog, orders, simulator
from app.core.errors import AppError
from app.core.schemas import (
    AllergenList,
    CartChange,
    CartView,
    DishAtPlace,
    MenuResult,
    OrderView,
    Preview,
    Rupees,
    SearchFilters,
    SearchResult,
)
from app.db.session import read_only

router = APIRouter(prefix="/api")

OrderId = Annotated[int, Path(ge=1, le=2**31 - 1)]
FOLLOW_SECONDS = 2  # how often a followed order is checked for a new status


class PreviewIn(BaseModel):
    max_total: Rupees | None = None


class PlaceIn(BaseModel):
    confirmation_id: str = Field(max_length=64)
    confirm_high_value: bool = False
    confirm_over_budget: bool = False


@router.get("/restaurants")
async def search_restaurants(
    filters: Annotated[SearchFilters, Query()], user_id: UserId, sessions: Db, settings: Config
) -> SearchResult:
    async with read_only(sessions) as session:
        diner = await catalog.load_diner(session, user_id, filters.exclude_allergens)
        return await catalog.search(session, diner, filters, enforce_hours=settings.enforce_hours)


@router.get("/dishes")
async def list_dishes(
    user_id: UserId,
    sessions: Db,
    settings: Config,
    exclude_allergens: Annotated[AllergenList, Query(default_factory=list)],
) -> list[DishAtPlace]:
    async with read_only(sessions) as session:
        diner = await catalog.load_diner(session, user_id, exclude_allergens)
        return await catalog.dishes(session, diner, enforce_hours=settings.enforce_hours)


@router.get("/restaurants/{restaurant_id}/menu")
async def get_menu(
    restaurant_id: str, user_id: UserId, sessions: Db, settings: Config
) -> MenuResult:
    async with read_only(sessions) as session:
        diner = await catalog.load_diner(session, user_id)
        return await catalog.get_menu(
            session, diner, restaurant_id, enforce_hours=settings.enforce_hours
        )


@router.get("/cart")
async def view_cart(user_id: UserId, sessions: Db, settings: Config) -> CartView:
    return await cart.view_cart(sessions, user_id, enforce_hours=settings.enforce_hours)


@router.post("/cart/items")
async def change_cart(
    body: CartChange, user_id: UserId, sessions: Db, settings: Config
) -> CartView:
    # The web app's own buttons stop at the limit. Assistants over MCP are asked to confirm
    # when they order instead.
    return await cart.change_cart(
        sessions, user_id, body, enforce_hours=settings.enforce_hours, hold_to_limit=True
    )


@router.delete("/cart/limit")
async def restore_limit(user_id: UserId, sessions: Db, settings: Config) -> CartView:
    await cart.restore_limit(sessions, user_id)
    return await cart.view_cart(sessions, user_id, enforce_hours=settings.enforce_hours)


@router.delete("/cart/allergens")
async def allow_again(user_id: UserId, sessions: Db, settings: Config) -> CartView:
    """A new chat: what the old one left out may be shown again. The profile still counts."""
    await cart.allow_again(sessions, user_id, None)
    return await cart.view_cart(sessions, user_id, enforce_hours=settings.enforce_hours)


@router.post("/orders/preview")
async def preview_order(
    body: PreviewIn, user_id: UserId, sessions: Db, settings: Config
) -> Preview:
    return await orders.preview_order(
        sessions, user_id, max_total=body.max_total, enforce_hours=settings.enforce_hours
    )


@router.post("/orders", status_code=201)
async def place_order(body: PlaceIn, user_id: UserId, sessions: Db, settings: Config) -> OrderView:
    return await orders.place_order(
        sessions,
        user_id,
        **body.model_dump(),
        enforce_hours=settings.enforce_hours,
        step_seconds=settings.order_step_seconds,
    )


@router.get("/orders")
async def list_orders(user_id: UserId, sessions: Db, settings: Config) -> list[OrderView]:
    return await orders.list_orders(sessions, user_id, step_seconds=settings.order_step_seconds)


@router.get("/orders/usual")
async def usual_order(user_id: UserId, sessions: Db, settings: Config) -> OrderView | None:
    """What they order most, if they have ordered at all."""
    try:
        return await orders.track_order(
            sessions, user_id, usual=True, step_seconds=settings.order_step_seconds
        )
    except AppError as error:
        if error.code == "NOT_FOUND":
            return None
        raise


@router.get("/orders/{order_id}")
async def track_order(
    order_id: OrderId, user_id: UserId, sessions: Db, settings: Config
) -> OrderView:
    return await orders.track_order(
        sessions, user_id, order_id, step_seconds=settings.order_step_seconds
    )


# Each open stream keeps checking the database, so opening them is limited.
@router.get("/orders/{order_id}/events", dependencies=[Depends(RateLimit(60))])
async def follow_order(
    order_id: OrderId, user_id: UserId, sessions: Db, settings: Config
) -> StreamingResponse:
    """The order now, and again at each new status until it is delivered or cancelled."""

    async def look() -> OrderView:
        return await orders.track_order(
            sessions, user_id, order_id, step_seconds=settings.order_step_seconds
        )

    first = await look()  # before the stream starts, so a wrong id is an ordinary 404

    async def events():
        order, sent = first, None
        while True:
            if order.status != sent:
                yield order.model_dump(mode="json")
                sent = order.status
            if sent in simulator.FINAL:
                return
            await asyncio.sleep(FOLLOW_SECONDS)
            order = await look()

    return event_stream(events())


@router.post("/orders/{order_id}/cancel")
async def cancel_order(
    order_id: OrderId, user_id: UserId, sessions: Db, settings: Config
) -> OrderView:
    return await orders.cancel_order(
        sessions, user_id, order_id, step_seconds=settings.order_step_seconds
    )
