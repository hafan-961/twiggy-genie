"""Typed inputs and outputs shared by the REST API and MCP.

None of these has a description field: dataset descriptions never leave the database.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field

from app.core.allergens import allergen_names

# Each allergy once and by the name on the labels, however it was written: see allergens.py.
AllergenList = Annotated[
    list[Annotated[str, Field(max_length=100)]],
    Field(max_length=20),
    AfterValidator(allergen_names),
]
MAX_RUPEES = 1_000_000  # more than any cart can cost
Rupees = Annotated[int, Field(gt=0, le=MAX_RUPEES)]
DishId = Annotated[str, Field(min_length=1, max_length=10)]

# The dataset's cuisines, so assistants don't guess names that find nothing.
CUISINES = (
    "Biryani",
    "Chinese",
    "Desserts",
    "Healthy",
    "North Indian",
    "Seafood",
    "South Indian",
    "Street Food",
)


class DishOut(BaseModel):
    id: str
    name: str
    price: int = Field(description="Rupees")
    veg_type: str
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (very hot)")
    allergens: list[str] = Field(description="As labelled by the restaurant")
    rating: float
    prep_minutes: int
    cuisine: str = Field(description="The restaurant's")
    city: str
    distance_km: float = Field(description="From your address to the restaurant")
    closes_at: datetime | None = Field(None, description="When the restaurant stops taking orders")
    eta_minutes: int | None = Field(description="Empty if the restaurant can't deliver to you")


class RestaurantInfo(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    open_hours: str
    is_open: bool = Field(description="False means it is not taking orders")
    price_band: int


class RestaurantHit(RestaurantInfo):
    eta_minutes: int = Field(description="Fastest of the matching dishes")
    matching_dishes: list[DishOut]


class DishAtPlace(DishOut):
    restaurant_id: str
    restaurant_name: str


class Suggestion(DishAtPlace):
    similar: bool = Field(description="Like what was asked for. If not, it's just well rated")
    over_limit: bool = Field(
        description="Costs more or takes longer than was asked, because nothing within that suits "
        "you. Get the user's agreement first"
    )


LONGEST_QUERY = 100


class SearchFilters(BaseModel):
    query: str | None = Field(None, max_length=LONGEST_QUERY, description="Dish or restaurant name")
    cuisine: str | None = None
    veg_only: bool = False
    jain_only: bool = False
    nonveg_only: bool = Field(False, description="The word non-veg in query does the same")
    max_price: int | None = Field(None, gt=0, description="Per dish, rupees")
    min_rating: float | None = Field(None, ge=0, le=5, description="Restaurant rating")
    max_eta_minutes: int | None = Field(None, gt=0)
    min_spice: int | None = Field(None, ge=0, le=5)
    max_spice: int | None = Field(None, ge=0, le=5)
    exclude_allergens: AllergenList = Field(default_factory=list)
    limit: int = Field(10, ge=1, le=30)


# closed: that restaurant is. unsuitable: it breaks your diet or allergies. limits: it's here, but
# not for this price, time or spice. unavailable: no open restaurant in your city has it.
NoMatch = Literal["closed", "unsuitable", "limits", "unavailable"]


class ClosedPlace(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    dish: str = Field(description="One of its dishes that suits you")
    opens_at: datetime | None = Field(description="Empty if it isn't known when it opens again")


class SearchResult(BaseModel):
    restaurants: list[RestaurantHit]
    reason: NoMatch | None = Field(None, description="If nothing matches: why")
    note: str | None = Field(None, description="The reason in words, to tell the user")
    instead: list[Suggestion] = Field([], description="If nothing matches: dishes that suit you")
    closed: list[ClosedPlace] = Field([], description="Not taking orders now")
    warnings: list[str] = []


class MenuResult(BaseModel):
    restaurant: RestaurantInfo
    deliverable: bool = Field(description="Open and in your city")
    dishes: list[DishOut] = Field(description="Only dishes that suit your diet and allergies")
    hidden_count: int = Field(description="Dishes hidden because of your diet or allergies")
    warnings: list[str] = []


class CartChange(BaseModel):
    dish_id: DishId
    quantity: int | None = Field(None, ge=0, le=50)
    mode: Literal["add", "set"] = "add"
    replace_dish_id: DishId | None = None
    exclude_allergens: AllergenList = Field(default_factory=list)
    max_total: Rupees | None = None


class CartLine(BaseModel):
    dish_id: str
    name: str
    restaurant_id: str
    restaurant_name: str
    quantity: int
    price: int
    line_total: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]


class Limits(BaseModel):
    diet: str
    allergens: list[str] = Field(description="Profile allergies plus ones added to this cart")
    default_budget: int | None
    max_total: int | None = Field(description="Limit given for this order")
    city: str
    address: str


class CartView(BaseModel):
    items: list[CartLine] = Field(description="They can be from several restaurants")
    total: int = Field(description="Rupees. There are no delivery fees or taxes.")
    eta_minutes: int | None = Field(description="Until the last dish arrives")
    warnings: list[str]
    requires: list[str] = Field(description="Flags place_order will need for this total")
    limits: Limits


class Preview(BaseModel):
    confirmation_id: str
    expires_at: datetime
    items: list[CartLine]
    total: int
    address: str
    eta_minutes: int = Field(description="Until the last dish arrives")
    requires: list[str] = Field(
        description="Set these to true in place_order, only if the user agreed to the total"
    )
    warnings: list[str]


class OrderLine(BaseModel):
    dish_id: str
    name: str
    restaurant_id: str
    restaurant_name: str
    quantity: int
    price: int


class StatusChange(BaseModel):
    status: str
    at: datetime


class OrderView(BaseModel):
    order_id: int
    status: str
    items: list[OrderLine]
    total: int
    address: str
    eta_minutes: int = Field(description="Delivery estimate to tell the user")
    placed_at: datetime
    timeline: list[StatusChange]
    seconds_to_delivery: int = Field(
        description="Time left on the sped-up demo clock, not the delivery estimate"
    )
    status_note: str | None = Field(description="Explains the demo clock; empty once cancelled")
    cancellable: bool
    times: int | None = Field(None, description="With usual=true: how often they ordered this")


# --- group orders. Only for the web app: guests' names never reach a model. ---


class FriendItem(BaseModel):
    dish_id: str
    name: str
    quantity: int


class JoinedFriend(BaseModel):
    name: str
    done: bool  # they said that they have chosen
    items: list[FriendItem]


class GroupView(BaseModel):
    """For the host."""

    link_made_at: datetime
    expires_at: datetime
    room_for: int
    friends: list[JoinedFriend]


class Invitation(BaseModel):
    host: str  # their first name
    city: str


class GroupDish(BaseModel):
    """A dish as guests see it. Nothing in it depends on where the host lives."""

    id: str
    name: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    rating: float
    prep_minutes: int
    cuisine: str
    city: str
    closes_at: datetime | None
    restaurant_id: str
    restaurant_name: str


class WhoAdded(BaseModel):
    name: str
    quantity: int
    you: bool = False


class GroupLine(BaseModel):
    dish_id: str
    name: str
    restaurant_name: str
    price: int
    quantity: int
    mine: int
    added_by: list[WhoAdded]


class GuestView(BaseModel):
    """For a guest: no address, budget, total or food rules of the host."""

    host: str
    city: str
    name: str  # their own
    done: bool
    expires_at: datetime
    items: list[GroupLine]
