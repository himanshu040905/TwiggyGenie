"""Typed output schemas and structured error helper for MCP tools."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field


def raise_mcp_error(code: str, message: str, **details: Any) -> None:
    """Raise a consistent JSON-encoded MCP ToolError without leaking internals."""
    payload: dict[str, Any] = {
        "error": True,
        "code": code,
        "message": message,
    }
    if details:
        payload["details"] = details
    raise ToolError(json.dumps(payload))


class MCPRestaurantResult(BaseModel):
    """Restaurant summary returned by ``search_restaurants``."""

    restaurant_id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    estimated_eta_minutes: int | None
    eta_source: str | None


class MCPDishResult(BaseModel):
    """Menu dish summary returned by ``get_menu``."""

    dish_id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    allergen_metadata_complete: bool = Field(
        description=(
            "True only when allergen metadata is complete. Never claim a dish is "
            "allergen-safe when this field is false."
        )
    )
    price: int
    prep_minutes: int
    rating: float
    estimated_eta_minutes: int | None
    eta_source: str | None


class MCPCartItemResult(BaseModel):
    """Single line item inside ``view_cart`` / ``add_to_cart`` responses."""

    id: str
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    quantity: int
    unit_price: int
    line_total: int


class MCPCartResult(BaseModel):
    """Authenticated user's active cart summary."""

    cart_id: str
    restaurant_id: str | None
    restaurant_name: str | None
    status: str
    item_count: int
    subtotal: int
    items: list[MCPCartItemResult]


class MCPOrderPreviewItemResult(BaseModel):
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    allergens: list[str]
    quantity: int
    unit_price: int
    line_total: int


class MCPOrderPreviewResult(BaseModel):
    """Result returned by ``preview_order``."""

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
    additional_confirmation_reason: str | None
    items: list[MCPOrderPreviewItemResult]


class MCPOrderItemResult(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: int
    line_total: int


class MCPOrderEventResult(BaseModel):
    previous_status: str | None
    new_status: str
    description: str | None
    created_at: datetime


class MCPOrderResult(BaseModel):
    """Order summary returned by ``place_order``, ``track_order``, and ``cancel_order``."""

    order_id: str
    status: str
    restaurant_id: str
    restaurant_name: str
    subtotal: int
    delivery_fee: int
    total_amount: int
    delivery_address_snapshot: str | None
    estimated_eta_minutes: int
    eta_source: str
    created_at: datetime
    updated_at: datetime
    items: list[MCPOrderItemResult]
    events: list[MCPOrderEventResult]
