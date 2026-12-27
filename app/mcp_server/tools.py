"""The 8 MCP tools. Each is a thin wrapper that calls app/core for the signed-in user.

Parameter names, types and descriptions here are what assistants see.
"""

from typing import Annotated, Literal

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from app.config import Settings
from app.core import cart, catalog, orders
from app.core.schemas import (
    CUISINES,
    LONGEST_QUERY,
    AllergenList,
    CartChange,
    CartView,
    DishId,
    MenuResult,
    OrderView,
    Preview,
    Rupees,
    SearchFilters,
    SearchResult,
)
from app.db.session import Sessions, read_only

READ = ToolAnnotations(readOnlyHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False)
DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True)

OrderId = Annotated[int, Field(ge=1, le=2**31 - 1)]


def current_user_id() -> int:
    token = get_access_token()
    assert token is not None, "the SDK rejects requests without a valid token"
    return int(token.client_id)


def register_tools(mcp: FastMCP, settings: Settings, sessions: Sessions) -> None:
    hours = settings.enforce_hours
    step = settings.order_step_seconds

    @mcp.tool(annotations=READ)
    async def search_restaurants(
        query: Annotated[
            str | None,
            Field(
                max_length=LONGEST_QUERY,
                description="Dish, restaurant or cuisine name. Leave diet and allergies out",
            ),
        ] = None,
        cuisine: Annotated[
            str | None,
            Field(description=f"Only if the user asked for one: {', '.join(CUISINES)}"),
        ] = None,
        veg_only: bool = False,
        jain_only: bool = False,
        max_price: Annotated[int | None, Field(gt=0, description="Per dish, rupees")] = None,
        min_rating: Annotated[float | None, Field(ge=0, le=5)] = None,
        max_eta_minutes: Annotated[int | None, Field(gt=0)] = None,
        min_spice: Annotated[
            int | None, Field(ge=0, le=5, description="4 or more is spicy")
        ] = None,
        max_spice: Annotated[int | None, Field(ge=0, le=5)] = None,
        exclude_allergens: AllergenList | None = None,
        limit: Annotated[int, Field(ge=1, le=30)] = 10,
    ) -> SearchResult:
        """Find open restaurants and dishes in your city. Results already respect your diet and
        allergies; exclude_allergens adds more for this search. If nothing matches, note says why
        and instead lists the closest dishes that suit you."""
        filters = SearchFilters(
            query=query,
            cuisine=cuisine,
            veg_only=veg_only,
            jain_only=jain_only,
            max_price=max_price,
            min_rating=min_rating,
            max_eta_minutes=max_eta_minutes,
            min_spice=min_spice,
            max_spice=max_spice,
            exclude_allergens=exclude_allergens or [],
            limit=limit,
        )
        async with read_only(sessions) as session:
            person = await catalog.load_diner(session, current_user_id(), filters.exclude_allergens)
            return await catalog.search(session, person, filters, enforce_hours=hours)

    @mcp.tool(annotations=READ)
    async def get_menu(restaurant_id: str) -> MenuResult:
        """Show a restaurant's menu. Dishes that break your diet or allergies are left out."""
        async with read_only(sessions) as session:
            person = await catalog.load_diner(session, current_user_id())
            return await catalog.get_menu(session, person, restaurant_id, enforce_hours=hours)

    @mcp.tool(annotations=WRITE)
    async def add_to_cart(
        dish_id: DishId,
        quantity: Annotated[
            int | None,
            Field(ge=0, le=50, description="Default 1, or the replaced dish's quantity"),
        ] = None,
        mode: Annotated[
            Literal["add", "set"],
            Field(
                description="add: increase by quantity. set: make it exactly quantity (0 removes)"
            ),
        ] = "add",
        replace_dish_id: Annotated[
            DishId | None, Field(description="Swap this cart dish for dish_id in one step")
        ] = None,
        exclude_allergens: Annotated[
            AllergenList | None,
            Field(description="Allergies the user mentioned. They stay on the cart."),
        ] = None,
        max_total: Annotated[
            Rupees | None, Field(description="The user's limit for this order, e.g. 'under 300'")
        ] = None,
        hold_to_limit: Annotated[
            bool,
            Field(description="Refuse it if the order would cost more than their limit or budget"),
        ] = False,
    ) -> CartView:
        """Add, change, swap or remove a dish. One order can have dishes from several restaurants.
        Dishes that break your diet or allergies are refused."""
        change = CartChange(
            dish_id=dish_id,
            quantity=quantity,
            mode=mode,
            replace_dish_id=replace_dish_id,
            exclude_allergens=exclude_allergens or [],
            max_total=max_total,
        )
        return await cart.change_cart(
            sessions, current_user_id(), change, enforce_hours=hours, hold_to_limit=hold_to_limit
        )

    @mcp.tool(annotations=READ)
    async def view_cart() -> CartView:
        """Show the cart, its total and the limits that apply to you."""
        return await cart.view_cart(sessions, current_user_id(), enforce_hours=hours)

    @mcp.tool(annotations=WRITE)
    async def preview_order(
        max_total: Annotated[
            Rupees | None, Field(description="The user's limit for this order")
        ] = None,
    ) -> Preview:
        """Check the cart and get a confirmation id (valid 10 minutes). Show the user the items,
        total and address, and ask them to say yes before calling place_order."""
        return await orders.preview_order(
            sessions, current_user_id(), max_total=max_total, enforce_hours=hours
        )

    @mcp.tool(annotations=DESTRUCTIVE)
    async def place_order(
        confirmation_id: Annotated[str, Field(max_length=64, description="From preview_order")],
        confirm_high_value: Annotated[
            bool, Field(description="Only if the user agreed to a total over 2000 rupees")
        ] = False,
        confirm_over_budget: Annotated[
            bool, Field(description="Only if the user agreed to go over their budget")
        ] = False,
    ) -> OrderView:
        """Place the previewed order. Call only after the user has seen the preview and said yes."""
        return await orders.place_order(
            sessions,
            current_user_id(),
            confirmation_id,
            confirm_high_value=confirm_high_value,
            confirm_over_budget=confirm_over_budget,
            enforce_hours=hours,
            step_seconds=step,
        )

    @mcp.tool(annotations=READ)
    async def track_order(
        order_id: Annotated[OrderId | None, Field(description="Default: your latest order")] = None,
        usual: Annotated[
            bool, Field(description="Show the order you place most often instead")
        ] = False,
        query: Annotated[
            str | None,
            Field(max_length=100, description="With usual: a restaurant or dish it must include"),
        ] = None,
    ) -> OrderView:
        """Show an order's status, timeline and dishes. To repeat your usual (usual=true) or your
        latest order, add its dishes to the cart."""
        return await orders.track_order(
            sessions, current_user_id(), order_id, usual=usual, query=query, step_seconds=step
        )

    @mcp.tool(annotations=DESTRUCTIVE)
    async def cancel_order(order_id: OrderId) -> OrderView:
        """Cancel an order that is still PLACED or ACCEPTED."""
        return await orders.cancel_order(sessions, current_user_id(), order_id, step_seconds=step)
