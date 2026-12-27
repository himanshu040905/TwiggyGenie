"""Pydantic v2 schemas for menu dishes."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

VegType = Literal["veg", "egg", "nonveg"]


def _reject_bool_for_number(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid numbers.")
    return value


class DishBase(BaseModel):
    """Shared dish attributes matching the dataset schema."""

    id: str = Field(..., min_length=1, max_length=32)
    restaurant_id: str = Field(..., min_length=1, max_length=32)
    name: str = Field(..., min_length=1, max_length=200)
    veg_type: VegType
    jain_friendly: bool
    spice_level: int = Field(..., ge=0, le=5)
    allergens: list[str] = Field(default_factory=list)
    price: int = Field(..., ge=0)
    prep_minutes: int = Field(..., ge=0)
    rating: float = Field(..., ge=0.0, le=5.0)


class DishImportSchema(DishBase):
    """Strict validation schema for importing dish records."""

    model_config = ConfigDict(extra="forbid")

    @field_validator("id", "restaurant_id", "name")
    @classmethod
    def validate_non_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Field must not be blank.")
        return value

    @field_validator("id", "restaurant_id")
    @classmethod
    def validate_exact_id(cls, value: str) -> str:
        if value != value.strip():
            raise ValueError("ID must not have leading or trailing spaces.")
        return value

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("Each allergen must be a non-empty string.")
        return value

    @field_validator("spice_level", "price", "prep_minutes", "rating", mode="before")
    @classmethod
    def reject_boolean_numbers(cls, value: object) -> object:
        return _reject_bool_for_number(value)

    @field_validator("jain_friendly", mode="before")
    @classmethod
    def require_boolean(cls, value: object) -> object:
        if not isinstance(value, bool):
            raise ValueError("jain_friendly must be a boolean.")
        return value


class DishOut(DishBase):
    """Response schema for a menu dish."""

    model_config = ConfigDict(from_attributes=True)

    estimated_eta_minutes: int | None = None
    eta_source: str | None = None
