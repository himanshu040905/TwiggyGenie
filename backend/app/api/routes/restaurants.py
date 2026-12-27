"""Restaurant and catalog statistics endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.restaurant import RestaurantOut, StatsOut
from app.services import catalog

router = APIRouter(prefix="/api", tags=["restaurants"])


def _validate_coordinates_pair(
    user_lat: float | None,
    user_lng: float | None,
) -> None:
    if (user_lat is None) != (user_lng is None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Both user_lat and user_lng must be provided together.",
        )


@router.get("/restaurants", response_model=list[RestaurantOut])
def get_restaurants(
    city: str | None = Query(default=None, description="Filter by city (case-insensitive)."),
    cuisine: str | None = Query(
        default=None,
        description="Filter by cuisine (case-insensitive).",
    ),
    vegetarian_only: bool = Query(
        default=False,
        description=(
            "If true, return only restaurants whose entire menu is strictly vegetarian "
            "(veg_type == 'veg')."
        ),
    ),
    min_rating: float | None = Query(
        default=None,
        ge=0.0,
        le=5.0,
        description="Minimum restaurant rating (0 to 5).",
    ),
    max_price_band: int | None = Query(
        default=None,
        ge=1,
        le=4,
        description="Maximum price band (1 to 4).",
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
) -> list[RestaurantOut]:
    """List restaurants with optional filters and delivery ETA estimates."""
    _validate_coordinates_pair(user_lat, user_lng)
    return catalog.discover_restaurants(
        db,
        city=city,
        cuisine=cuisine,
        vegetarian_only=vegetarian_only,
        min_rating=min_rating,
        max_price_band=max_price_band,
        max_eta_minutes=max_eta_minutes,
        user_lat=user_lat,
        user_lng=user_lng,
    )


@router.get("/restaurants/{restaurant_id}", response_model=RestaurantOut)
def get_restaurant(
    restaurant_id: str,
    db: Session = Depends(get_db),
) -> RestaurantOut:
    """Return details for a single restaurant by exact ID."""
    restaurant = catalog.get_restaurant_by_id(db, restaurant_id)
    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )
    return RestaurantOut.model_validate(restaurant)


@router.get("/stats", response_model=StatsOut)
def get_stats(db: Session = Depends(get_db)) -> StatsOut:
    """Return aggregate restaurant, dish, city, and cuisine statistics."""
    return catalog.get_catalog_stats(db)
