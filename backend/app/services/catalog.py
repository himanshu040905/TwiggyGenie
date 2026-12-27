"""Query service helpers for restaurants, menus, and dataset statistics."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.schemas.dish import DishOut
from app.schemas.restaurant import RestaurantOut, StatsOut
from app.services import eta as eta_service
from app.services import policy as policy_service


def list_restaurants(
    db: Session,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    vegetarian_only: bool = False,
    min_rating: float | None = None,
    max_price_band: int | None = None,
) -> list[Restaurant]:
    """Return restaurants matching the supplied filters, ordered by ID."""
    stmt = select(Restaurant)

    if city:
        stmt = stmt.where(func.lower(Restaurant.city) == city.strip().lower())

    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())

    if vegetarian_only:
        # Strict food-safety definition: restaurant has at least one dish
        # and zero non-vegetarian dishes (egg/nonveg excluded).
        has_any_dish = exists(
            select(1).where(Dish.restaurant_id == Restaurant.id)
        )
        has_non_veg_dish = exists(
            select(1).where(
                Dish.restaurant_id == Restaurant.id,
                Dish.veg_type != "veg",
            )
        )
        stmt = stmt.where(has_any_dish, ~has_non_veg_dish)

    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)

    if max_price_band is not None:
        stmt = stmt.where(Restaurant.price_band <= max_price_band)

    stmt = stmt.order_by(Restaurant.id.asc())
    return list(db.scalars(stmt).all())


def discover_restaurants(
    db: Session,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    vegetarian_only: bool = False,
    min_rating: float | None = None,
    max_price_band: int | None = None,
    max_eta_minutes: int | None = None,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> list[RestaurantOut]:
    """List restaurants with estimated delivery ETA and optional max ETA filtering."""
    restaurants = list_restaurants(
        db,
        city=city,
        cuisine=cuisine,
        vegetarian_only=vegetarian_only,
        min_rating=min_rating,
        max_price_band=max_price_band,
    )
    if not restaurants:
        return []

    restaurant_ids = [r.id for r in restaurants]
    min_prep_rows = db.execute(
        select(Dish.restaurant_id, func.min(Dish.prep_minutes))
        .where(Dish.restaurant_id.in_(restaurant_ids))
        .group_by(Dish.restaurant_id)
    ).all()
    min_prep_by_restaurant: dict[str, int] = {
        row[0]: int(row[1]) for row in min_prep_rows if row[1] is not None
    }

    results: list[RestaurantOut] = []
    for restaurant in restaurants:
        out = RestaurantOut.model_validate(restaurant)
        min_prep = min_prep_by_restaurant.get(restaurant.id)

        if min_prep is not None:
            estimate = eta_service.estimate_delivery_eta(
                min_prep,
                restaurant.lat,
                restaurant.lng,
                user_lat=user_lat,
                user_lng=user_lng,
            )
            out.estimated_eta_minutes = estimate.eta_minutes
            out.eta_source = estimate.source

        if max_eta_minutes is not None:
            if out.estimated_eta_minutes is None or out.estimated_eta_minutes > max_eta_minutes:
                continue

        results.append(out)

    return results


def get_restaurant_by_id(db: Session, restaurant_id: str) -> Restaurant | None:
    """Fetch a single restaurant by its exact string ID."""
    return db.get(Restaurant, restaurant_id)


def get_restaurant_menu(db: Session, restaurant_id: str) -> list[Dish] | None:
    """Return all dishes for a restaurant ordered by ID, or None if missing."""
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        return None

    stmt = (
        select(Dish)
        .where(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.id.asc())
    )
    return list(db.scalars(stmt).all())


def get_restaurant_menu_filtered(
    db: Session,
    restaurant_id: str,
    *,
    dietary_preference: str | None = None,
    exclude_allergens: Iterable[str] | None = None,
    max_eta_minutes: int | None = None,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> list[DishOut] | None:
    """Return restaurant dishes filtered by dietary/allergen policy and ETA."""
    restaurant = db.get(Restaurant, restaurant_id)
    if restaurant is None:
        return None

    stmt = (
        select(Dish)
        .where(Dish.restaurant_id == restaurant_id)
        .order_by(Dish.id.asc())
    )
    dishes = list(db.scalars(stmt).all())
    dishes = policy_service.filter_dishes_by_policy(
        dishes,
        dietary_preference=dietary_preference,
        user_allergens=exclude_allergens,
    )

    results: list[DishOut] = []
    for dish in dishes:
        estimate = eta_service.estimate_delivery_eta(
            dish.prep_minutes,
            restaurant.lat,
            restaurant.lng,
            user_lat=user_lat,
            user_lng=user_lng,
        )
        if max_eta_minutes is not None and estimate.eta_minutes > max_eta_minutes:
            continue
        out = DishOut.model_validate(dish)
        out.estimated_eta_minutes = estimate.eta_minutes
        out.eta_source = estimate.source
        results.append(out)

    return results


def get_catalog_stats(db: Session) -> StatsOut:
    """Return aggregate restaurant, dish, city, and cuisine statistics."""
    restaurant_count = int(db.scalar(select(func.count(Restaurant.id))) or 0)
    dish_count = int(db.scalar(select(func.count(Dish.id))) or 0)
    cities = list(
        db.scalars(select(Restaurant.city).distinct().order_by(Restaurant.city.asc())).all()
    )
    cuisines = list(
        db.scalars(
            select(Restaurant.cuisine).distinct().order_by(Restaurant.cuisine.asc())
        ).all()
    )
    return StatsOut(
        restaurant_count=restaurant_count,
        dish_count=dish_count,
        cities=cities,
        cuisines=cuisines,
    )
