"""Pydantic v2 schemas for restaurants, stats, and health responses."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _reject_bool_for_number(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid numbers.")
    return value


class RestaurantBase(BaseModel):
    """Shared restaurant attributes matching the dataset schema."""

    id: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=200)
    city: str = Field(..., min_length=1, max_length=100)
    cuisine: str = Field(..., min_length=1, max_length=100)
    description: str = Field(...)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lng: float = Field(..., ge=-180.0, le=180.0)
    rating: float = Field(..., ge=0.0, le=5.0)
    open_hours: str = Field(..., min_length=1, max_length=50)
    is_open: bool
    price_band: int = Field(..., ge=1, le=4)


class RestaurantImportSchema(RestaurantBase):
    """Strict validation schema for importing restaurant records."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("id", "name", "city", "cuisine", "open_hours")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Field must not be blank.")
        return value

    @field_validator("id")
    @classmethod
    def validate_exact_id(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("Restaurant ID must not have leading or trailing spaces.")
        return value

    @field_validator("lat", "lng", "rating", "price_band", mode="before")
    @classmethod
    def reject_boolean_numbers(cls, value: object) -> object:
        return _reject_bool_for_number(value)

    @field_validator("is_open", mode="before")
    @classmethod
    def require_boolean(cls, value: object) -> object:
        if not isinstance(value, bool):
            raise ValueError("is_open must be a boolean.")
        return value


class RestaurantOut(RestaurantBase):
    """Response schema for a restaurant record."""

    model_config = ConfigDict(from_attributes=True)

    estimated_eta_minutes: int | None = None
    eta_source: str | None = None


class StatsOut(BaseModel):
    """Aggregate dataset statistics."""

    restaurant_count: int = Field(..., ge=0)
    dish_count: int = Field(..., ge=0)
    cities: list[str]
    cuisines: list[str]


class HealthOut(BaseModel):
    """Application health response."""

    status: str
    app_name: str
    version: str
    environment: str
    database: str
