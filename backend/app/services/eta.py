"""Delivery ETA estimation helpers.

Uses restaurant coordinates and caller-supplied user coordinates when both are
provided (Haversine distance adjusted for urban road routing). When precise
coordinates are unavailable, falls back to a documented flat city-level travel
time without inventing user addresses or coordinates.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

EARTH_RADIUS_KM = 6371.0
URBAN_ROAD_FACTOR = 1.25
AVERAGE_DELIVERY_SPEED_KMH = 22.0
MIN_COORDINATE_TRAVEL_MINUTES = 5
CITY_FALLBACK_TRAVEL_MINUTES = 20


@dataclass(frozen=True)
class ETAEstimate:
    """Computed delivery ETA with explicit source metadata."""

    eta_minutes: int
    travel_minutes: int
    prep_minutes: int
    source: str  # "coordinates" or "city_fallback"


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Return great-circle distance in kilometers between two coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def estimate_travel_minutes(
    restaurant_lat: float,
    restaurant_lng: float,
    *,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> tuple[int, str]:
    """Estimate travel time in minutes and indicate whether coordinates were used."""
    if user_lat is not None and user_lng is not None:
        direct_km = haversine_km(restaurant_lat, restaurant_lng, user_lat, user_lng)
        road_km = direct_km * URBAN_ROAD_FACTOR
        raw_minutes = math.ceil((road_km / AVERAGE_DELIVERY_SPEED_KMH) * 60.0)
        return max(MIN_COORDINATE_TRAVEL_MINUTES, raw_minutes), "coordinates"

    return CITY_FALLBACK_TRAVEL_MINUTES, "city_fallback"


def estimate_delivery_eta(
    prep_minutes: int,
    restaurant_lat: float,
    restaurant_lng: float,
    *,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> ETAEstimate:
    """Estimate total delivery ETA = dish prep time + travel time."""
    travel_minutes, source = estimate_travel_minutes(
        restaurant_lat,
        restaurant_lng,
        user_lat=user_lat,
        user_lng=user_lng,
    )
    return ETAEstimate(
        eta_minutes=prep_minutes + travel_minutes,
        travel_minutes=travel_minutes,
        prep_minutes=prep_minutes,
        source=source,
    )
