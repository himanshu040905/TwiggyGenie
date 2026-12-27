"""Pydantic v2 schemas for order preview, placement, tracking, and lifecycle events."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

OrderStatusType = Literal[
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
]


class OrderPreviewRequest(BaseModel):
    """Optional request payload for generating an order preview."""

    model_config = ConfigDict(extra="forbid")

    user_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    user_lng: float | None = Field(default=None, ge=-180.0, le=180.0)

    @model_validator(mode="after")
    def validate_coordinate_pair(self) -> OrderPreviewRequest:
        if (self.user_lat is None) != (self.user_lng is None):
            raise ValueError("Both user_lat and user_lng must be provided together.")
        return self


class OrderPreviewItemOut(BaseModel):
    """Line item summary included in an order preview."""

    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    quantity: int
    unit_price: int
    line_total: int


class OrderPreviewOut(BaseModel):
    """Server-computed order preview with a single-use expiring confirmation ID."""

    confirmation_id: str
    expires_at: datetime
    restaurant_id: str
    restaurant_name: str
    delivery_address_snapshot: str | None
    subtotal: int
    delivery_fee: int
    total_amount: int
    estimated_eta_minutes: int
    eta_source: str
    requires_additional_confirmation: bool
    additional_confirmation_reason: str | None = None
    items: list[OrderPreviewItemOut]


class OrderPlaceRequest(BaseModel):
    """Request payload for placing an order using a server-issued confirmation ID.

    Prices, totals, and user IDs are strictly forbidden from clients.
    """

    model_config = ConfigDict(extra="forbid")

    confirmation_id: str = Field(..., min_length=16, max_length=64)
    additional_confirmation: bool = Field(
        default=False,
        description=(
            "Required to be true when placing an order whose total exceeds INR 2,000."
        ),
    )


class OrderCancelRequest(BaseModel):
    """Optional cancellation reason."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=300)


class OrderItemOut(BaseModel):
    """Persisted order item snapshot."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    dish_id: str
    dish_name_snapshot: str
    quantity: int
    unit_price_snapshot: int
    line_total: int


class OrderEventOut(BaseModel):
    """Append-only order lifecycle event record."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    previous_status: OrderStatusType | None
    new_status: OrderStatusType
    description: str | None
    created_at: datetime


class OrderSummaryOut(BaseModel):
    """Order summary returned in list endpoints."""

    id: str
    user_id: str
    restaurant_id: str
    restaurant_name: str
    status: OrderStatusType
    subtotal: int
    delivery_fee: int
    total_amount: int
    delivery_address_snapshot: str | None
    estimated_eta_minutes: int
    eta_source: str
    item_count: int
    created_at: datetime
    updated_at: datetime


class OrderDetailOut(OrderSummaryOut):
    """Full order details including immutable line items and event history."""

    items: list[OrderItemOut]
    events: list[OrderEventOut]
