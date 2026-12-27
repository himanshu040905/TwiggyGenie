"""Pydantic v2 schemas for authenticated cart operations."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _reject_bool_for_int(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid integers.")
    return value


class CartItemAdd(BaseModel):
    """Request payload for adding a dish to the active cart.

    Prices, totals, and user IDs are never accepted from clients.
    """

    model_config = ConfigDict(extra="forbid")

    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart: bool = Field(
        default=False,
        description=(
            "Set to true to confirm clearing the existing cart when adding a dish "
            "from a different restaurant."
        ),
    )

    @field_validator("dish_id")
    @classmethod
    def validate_dish_id(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("dish_id must not be blank.")
        return stripped

    @field_validator("quantity", mode="before")
    @classmethod
    def reject_boolean_quantity(cls, value: object) -> object:
        return _reject_bool_for_int(value)


class CartItemUpdate(BaseModel):
    """Request payload for updating a cart item's quantity."""

    model_config = ConfigDict(extra="forbid")

    quantity: int = Field(..., ge=1, le=50)

    @field_validator("quantity", mode="before")
    @classmethod
    def reject_boolean_quantity(cls, value: object) -> object:
        return _reject_bool_for_int(value)


class CartItemOut(BaseModel):
    """Response schema for a single cart line item."""

    id: str
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    quantity: int
    unit_price_snapshot: int
    line_subtotal: int


class CartOut(BaseModel):
    """Response schema for the authenticated user's active cart."""

    id: str
    user_id: str
    restaurant_id: str | None
    restaurant_name: str | None
    status: str
    item_count: int
    subtotal: int
    items: list[CartItemOut]
    updated_at: datetime
