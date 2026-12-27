"""Pydantic v2 schemas for user authentication and dietary profiles."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

DietaryPreference = Literal["veg", "jain", "eggetarian", "nonveg"]
_MAX_PASSWORD_BYTES = 72


def _reject_bool_for_int(value: object) -> object:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid integers.")
    return value


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _normalize_allergens(value: list[str]) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ValueError("Each allergen must be a non-empty string.")
        cleaned = item.strip().lower()
        if cleaned not in seen:
            seen.add(cleaned)
            normalized.append(cleaned)
    return normalized


class UserRegister(BaseModel):
    """Request payload for registering a new user account."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    full_name: str | None = Field(default=None, max_length=120)
    city: str = Field(..., min_length=1, max_length=100)
    delivery_address: str | None = Field(default=None, max_length=500)
    dietary_preference: DietaryPreference = "veg"
    allergens: list[str] = Field(default_factory=list)
    default_budget_inr: int = Field(default=500, ge=1, le=100000)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Password must not be blank.")
        if len(value.encode("utf-8")) > _MAX_PASSWORD_BYTES:
            raise ValueError(
                f"Password must not exceed {_MAX_PASSWORD_BYTES} UTF-8 bytes."
            )
        return value

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("City must not be blank.")
        return stripped

    @field_validator("full_name", "delivery_address")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _normalize_optional_text(value)

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        return _normalize_allergens(value)

    @field_validator("default_budget_inr", mode="before")
    @classmethod
    def reject_boolean_budget(cls, value: object) -> object:
        return _reject_bool_for_int(value)


class UserLogin(BaseModel):
    """Request payload for user login."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=72)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class UserUpdate(BaseModel):
    """Request payload for updating the authenticated user's profile.

    Account identity fields (``id``, ``email``, ``hashed_password``) are
    excluded and rejected via ``extra='forbid'``.
    """

    model_config = ConfigDict(extra="forbid")

    full_name: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    delivery_address: str | None = Field(default=None, max_length=500)
    dietary_preference: DietaryPreference | None = None
    allergens: list[str] | None = None
    default_budget_inr: int | None = Field(default=None, ge=1, le=100000)

    @field_validator("city")
    @classmethod
    def validate_city_if_provided(cls, value: str | None) -> str:
        if value is None or not value.strip():
            raise ValueError("City must not be null or blank.")
        return value.strip()

    @field_validator("dietary_preference")
    @classmethod
    def validate_diet_if_provided(
        cls, value: DietaryPreference | None
    ) -> DietaryPreference:
        if value is None:
            raise ValueError("dietary_preference must not be null.")
        return value

    @field_validator("allergens")
    @classmethod
    def validate_allergens_if_provided(cls, value: list[str] | None) -> list[str]:
        if value is None:
            raise ValueError("allergens must not be null.")
        return _normalize_allergens(value)

    @field_validator("default_budget_inr", mode="before")
    @classmethod
    def reject_boolean_budget(cls, value: object) -> object:
        if value is None:
            raise ValueError("default_budget_inr must not be null.")
        return _reject_bool_for_int(value)

    @field_validator("full_name", "delivery_address")
    @classmethod
    def clean_optional_text(cls, value: str | None) -> str | None:
        return _normalize_optional_text(value)


class UserOut(BaseModel):
    """Public user profile response (never exposes password hashes)."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    email: EmailStr
    full_name: str | None
    city: str
    delivery_address: str | None
    dietary_preference: DietaryPreference
    allergens: list[str]
    default_budget_inr: int
    created_at: datetime
    updated_at: datetime


class TokenOut(BaseModel):
    """JWT access token response returned on login."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut
