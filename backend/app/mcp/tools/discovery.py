"""Discovery MCP tools: ``search_restaurants`` and ``get_menu``."""

from __future__ import annotations

from mcp.server import MCPServer
from sqlalchemy import select

from app.mcp.context import SessionFactory, get_authenticated_user, open_db_session
from app.mcp.schemas import MCPDishResult, MCPRestaurantResult, raise_mcp_error
from app.models.dish import Dish
from app.schemas.user import DietaryPreference
from app.services import catalog
from app.services import policy as policy_service

_DIET_STRICTNESS: dict[str, int] = {
    "nonveg": 0,
    "eggetarian": 1,
    "veg": 2,
    "jain": 3,
}


def _resolve_effective_diet(
    profile_diet: str,
    requested_diet: DietaryPreference | None,
) -> str:
    """Apply the user's mandatory dietary profile and never allow widening it."""
    if requested_diet is None:
        return profile_diet
    profile_rank = _DIET_STRICTNESS.get(profile_diet, 0)
    requested_rank = _DIET_STRICTNESS.get(requested_diet, 0)
    return requested_diet if requested_rank >= profile_rank else profile_diet


def _resolve_effective_allergens(
    profile_allergens: list[str] | None,
    requested_allergens: list[str] | None,
) -> list[str]:
    """Always union mandatory profile allergens with optional session exclusions."""
    return policy_service.normalize_allergens(
        [*(profile_allergens or []), *(requested_allergens or [])]
    )


def register_discovery_tools(
    mcp: MCPServer,
    session_factory: SessionFactory | None = None,
) -> None:
    """Register ``search_restaurants`` and ``get_menu`` on the MCP server."""

    @mcp.tool(
        name="search_restaurants",
        description=(
            "Search restaurants by optional city, cuisine, minimum rating, maximum "
            "price band (1-4), maximum delivery ETA in minutes, dietary preference "
            "(veg, jain, eggetarian, nonveg), and excluded allergens. Automatically "
            "enforces the authenticated user's profile dietary and allergen rules "
            "when optional filters are omitted and prevents bypassing them. Returns "
            "open/closed status and ETA estimates."
        ),
        structured_output=True,
    )
    def search_restaurants(
        city: str | None = None,
        cuisine: str | None = None,
        min_rating: float | None = None,
        max_price_band: int | None = None,
        max_eta_minutes: int | None = None,
        dietary_preference: DietaryPreference | None = None,
        exclude_allergens: list[str] | None = None,
    ) -> list[MCPRestaurantResult]:
        if min_rating is not None and not (0.0 <= min_rating <= 5.0):
            raise_mcp_error("VALIDATION_ERROR", "min_rating must be between 0 and 5.")
        if max_price_band is not None and not (1 <= max_price_band <= 4):
            raise_mcp_error("VALIDATION_ERROR", "max_price_band must be between 1 and 4.")
        if max_eta_minutes is not None and max_eta_minutes < 1:
            raise_mcp_error("VALIDATION_ERROR", "max_eta_minutes must be at least 1.")

        with open_db_session(session_factory) as db:
            user = get_authenticated_user(db)
            effective_diet = _resolve_effective_diet(
                user.dietary_preference,
                dietary_preference,
            )
            effective_allergens = _resolve_effective_allergens(
                user.allergens,
                exclude_allergens,
            )

            restaurants = catalog.discover_restaurants(
                db,
                city=city,
                cuisine=cuisine,
                min_rating=min_rating,
                max_price_band=max_price_band,
                max_eta_minutes=max_eta_minutes,
            )

            # Always enforce effective dietary and allergen safety via the policy service.
            if (effective_diet != "nonveg" or effective_allergens) and restaurants:
                restaurant_ids = [r.id for r in restaurants]
                dishes = list(
                    db.scalars(
                        select(Dish).where(Dish.restaurant_id.in_(restaurant_ids))
                    ).all()
                )
                eligible_ids: set[str] = set()
                for dish in dishes:
                    if dish.restaurant_id in eligible_ids:
                        continue
                    evaluation = policy_service.evaluate_dish_safety(
                        dish,
                        dietary_preference=effective_diet,
                        user_allergens=effective_allergens,
                    )
                    if evaluation.allowed:
                        eligible_ids.add(dish.restaurant_id)
                restaurants = [r for r in restaurants if r.id in eligible_ids]

            return [
                MCPRestaurantResult(
                    restaurant_id=r.id,
                    name=r.name,
                    city=r.city,
                    cuisine=r.cuisine,
                    rating=r.rating,
                    price_band=r.price_band,
                    is_open=r.is_open,
                    estimated_eta_minutes=r.estimated_eta_minutes,
                    eta_source=r.eta_source,
                )
                for r in restaurants
            ]

    @mcp.tool(
        name="get_menu",
        description=(
            "Fetch menu dishes for a restaurant ID with optional dietary preference "
            "(veg, jain, eggetarian, nonveg), excluded allergens, and maximum delivery "
            "ETA filters. Automatically enforces the authenticated user's profile "
            "dietary and allergen rules when optional filters are omitted and prevents "
            "bypassing them. Never claim a dish is allergen-safe if allergen metadata "
            "is incomplete."
        ),
        structured_output=True,
    )
    def get_menu(
        restaurant_id: str,
        dietary_preference: DietaryPreference | None = None,
        exclude_allergens: list[str] | None = None,
        max_eta_minutes: int | None = None,
    ) -> list[MCPDishResult]:
        if not restaurant_id or not restaurant_id.strip():
            raise_mcp_error("VALIDATION_ERROR", "restaurant_id is required.")
        if max_eta_minutes is not None and max_eta_minutes < 1:
            raise_mcp_error("VALIDATION_ERROR", "max_eta_minutes must be at least 1.")

        with open_db_session(session_factory) as db:
            user = get_authenticated_user(db)
            effective_diet = _resolve_effective_diet(
                user.dietary_preference,
                dietary_preference,
            )
            effective_allergens = _resolve_effective_allergens(
                user.allergens,
                exclude_allergens,
            )

            dishes = catalog.get_restaurant_menu_filtered(
                db,
                restaurant_id.strip(),
                dietary_preference=effective_diet,
                exclude_allergens=effective_allergens or None,
                max_eta_minutes=max_eta_minutes,
            )
            if dishes is None:
                raise_mcp_error(
                    "RESTAURANT_NOT_FOUND",
                    f"Restaurant '{restaurant_id}' not found.",
                )

            results: list[MCPDishResult] = []
            for d in dishes:
                dish_obj = db.get(Dish, d.id)
                eval_result = policy_service.evaluate_dish_safety(
                    dish_obj if dish_obj is not None else d,  # type: ignore[arg-type]
                    dietary_preference=None,
                    user_allergens=[],
                )
                results.append(
                    MCPDishResult(
                        dish_id=d.id,
                        restaurant_id=d.restaurant_id,
                        name=d.name,
                        veg_type=d.veg_type,
                        jain_friendly=d.jain_friendly,
                        spice_level=d.spice_level,
                        allergens=list(d.allergens) if isinstance(d.allergens, list) else [],
                        allergen_metadata_complete=eval_result.metadata_complete,
                        price=d.price,
                        prep_minutes=d.prep_minutes,
                        rating=d.rating,
                        estimated_eta_minutes=d.estimated_eta_minutes,
                        eta_source=d.eta_source,
                    )
                )
            return results
