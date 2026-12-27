"""Automated evaluator token provisioning endpoint."""

from __future__ import annotations

import logging
import secrets
import uuid

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import create_access_token, hash_password
from app.models.user import User
from app.schemas.user import DietaryPreference
from app.services import policy as policy_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/eval", tags=["evaluation"])


class EvalTokenRequest(BaseModel):
    """Input contract for ``POST /api/eval/token``."""

    model_config = ConfigDict(extra="forbid")

    diet: DietaryPreference
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(..., min_length=1, max_length=100)
    budget: int = Field(default=500, ge=1, le=100000)

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("City must not be blank.")
        return stripped

    @field_validator("allergens")
    @classmethod
    def validate_allergens(cls, value: list[str]) -> list[str]:
        cleaned_items: list[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("Each allergen must be a non-empty string.")
            cleaned_items.append(item)
        return policy_service.normalize_allergens(cleaned_items)

    @field_validator("budget", mode="before")
    @classmethod
    def reject_boolean_budget(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid integers.")
        return value


class EvalTokenResponse(BaseModel):
    """Exact response contract for ``POST /api/eval/token``."""

    token: str


@router.post(
    "/token",
    response_model=EvalTokenResponse,
    status_code=status.HTTP_200_OK,
)
def create_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    """Create a fresh isolated evaluator user and return its JWT bearer token.

    Maps ``diet`` -> ``dietary_preference``, ``budget`` -> ``default_budget_inr``,
    and ``city`` / ``allergens`` directly onto the new user profile. Never
    exposes user credentials, password hashes, or signing secrets.
    """
    unique_suffix = uuid.uuid4().hex
    email = f"eval.{unique_suffix}@example.com"
    random_password = secrets.token_urlsafe(32)

    user = User(
        email=email,
        hashed_password=hash_password(random_password),
        full_name=None,
        city=payload.city,
        delivery_address=None,
        dietary_preference=payload.diet,
        allergens=list(payload.allergens),
        default_budget_inr=payload.budget,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    access_token, _ = create_access_token(subject=user.id)
    logger.info(
        "Issued eval token for fresh user (city=%s, diet=%s, allergen_count=%d).",
        user.city,
        user.dietary_preference,
        len(user.allergens),
    )
    return EvalTokenResponse(token=access_token)
