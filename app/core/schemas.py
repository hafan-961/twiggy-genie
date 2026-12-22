"""Typed inputs and outputs shared by the REST API and MCP.

None of these has a description field: dataset descriptions never leave the database.
"""

from pydantic import BaseModel, Field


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


class SearchFilters(BaseModel):
    query: str | None = Field(None, description="Dish or restaurant name")
    cuisine: str | None = None
    veg_only: bool = False
    max_price: int | None = Field(None, gt=0, description="Per dish, rupees")
    min_rating: float | None = Field(None, ge=0, le=5, description="Restaurant rating")
    max_eta_minutes: int | None = Field(None, gt=0)
    min_spice: int | None = Field(None, ge=0, le=5)
    max_spice: int | None = Field(None, ge=0, le=5)
    exclude_allergens: list[str] = Field(default_factory=list)
    limit: int = Field(10, ge=1, le=30)


class SearchResult(BaseModel):
    restaurants: list[RestaurantHit]
    note: str | None = None
    warnings: list[str] = []


class MenuResult(BaseModel):
    restaurant: RestaurantInfo
    deliverable: bool = Field(description="Open and in your city")
    dishes: list[DishOut] = Field(description="Only dishes that suit your diet and allergies")
    hidden_count: int = Field(description="Dishes hidden because of your diet or allergies")
    warnings: list[str] = []
