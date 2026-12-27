"""Restaurant menu endpoints with dietary, allergen, and ETA filtering."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.dish import DishOut
from app.schemas.user import DietaryPreference
from app.services import catalog

router = APIRouter(prefix="/api", tags=["menu"])


@router.get("/restaurants/{restaurant_id}/menu", response_model=list[DishOut])
def get_restaurant_menu(
    restaurant_id: str,
    dietary_preference: DietaryPreference | None = Query(
        default=None,
        description="Filter menu by dietary preference: veg, jain, eggetarian, or nonveg.",
    ),
    exclude_allergens: list[str] | None = Query(
        default=None,
        description="Exclude dishes containing any specified allergen (repeatable param).",
    ),
    max_eta_minutes: int | None = Query(
        default=None,
        ge=1,
        description="Maximum estimated delivery ETA in minutes.",
    ),
    user_lat: float | None = Query(
        default=None,
        ge=-90.0,
        le=90.0,
        description="Optional user latitude for coordinate-based ETA.",
    ),
    user_lng: float | None = Query(
        default=None,
        ge=-180.0,
        le=180.0,
        description="Optional user longitude for coordinate-based ETA.",
    ),
    db: Session = Depends(get_db),
) -> list[DishOut]:
    """Return menu dishes for the given restaurant ID with optional safety/ETA filters."""
    if (user_lat is None) != (user_lng is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Both user_lat and user_lng must be provided together.",
        )

    dishes = catalog.get_restaurant_menu_filtered(
        db,
        restaurant_id,
        dietary_preference=dietary_preference,
        exclude_allergens=exclude_allergens,
        max_eta_minutes=max_eta_minutes,
        user_lat=user_lat,
        user_lng=user_lng,
    )
    if dishes is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )
    return dishes
