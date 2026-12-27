"""Cart MCP tools: ``add_to_cart`` and ``view_cart``."""

from __future__ import annotations

from mcp.server import MCPServer

from app.mcp.context import SessionFactory, get_authenticated_user, open_db_session
from app.mcp.schemas import MCPCartItemResult, MCPCartResult, raise_mcp_error
from app.schemas.cart import CartOut
from app.services import cart as cart_service


def _to_mcp_cart(cart: CartOut) -> MCPCartResult:
    return MCPCartResult(
        cart_id=cart.id,
        restaurant_id=cart.restaurant_id,
        restaurant_name=cart.restaurant_name,
        status=cart.status,
        item_count=cart.item_count,
        subtotal=cart.subtotal,
        items=[
            MCPCartItemResult(
                id=item.id,
                dish_id=item.dish_id,
                dish_name=item.dish_name,
                veg_type=item.veg_type,
                jain_friendly=item.jain_friendly,
                allergens=list(item.allergens),
                quantity=item.quantity,
                unit_price=item.unit_price_snapshot,
                line_total=item.line_subtotal,
            )
            for item in cart.items
        ],
    )


def register_cart_tools(
    mcp: MCPServer,
    session_factory: SessionFactory | None = None,
) -> None:
    """Register ``add_to_cart`` and ``view_cart`` on the MCP server."""

    @mcp.tool(
        name="add_to_cart",
        description=(
            "Add a dish to the authenticated user's active cart by dish_id and "
            "positive quantity. Enforces restaurant open status, dietary/allergen "
            "safety, and single-restaurant cart rules. Set replace_cart=true only "
            "after explicit user confirmation to switch restaurants."
        ),
        structured_output=True,
    )
    def add_to_cart(
        dish_id: str,
        quantity: int,
        replace_cart: bool = False,
    ) -> MCPCartResult:
        if not dish_id or not dish_id.strip():
            raise_mcp_error("VALIDATION_ERROR", "dish_id is required.")
        if isinstance(quantity, bool) or quantity < 1:
            raise_mcp_error("VALIDATION_ERROR", "quantity must be a positive integer.")

        with open_db_session(session_factory) as db:
            user = get_authenticated_user(db)
            try:
                cart = cart_service.add_item_to_cart(
                    db,
                    user,
                    dish_id=dish_id.strip(),
                    quantity=quantity,
                    replace_cart=replace_cart,
                )
            except cart_service.DishNotFoundError as exc:
                raise_mcp_error("DISH_NOT_FOUND", str(exc))
            except cart_service.RestaurantClosedError as exc:
                raise_mcp_error("RESTAURANT_CLOSED", str(exc))
            except cart_service.SafetyPolicyViolationError as exc:
                raise_mcp_error(
                    "SAFETY_POLICY_VIOLATION",
                    str(exc),
                    reasons=exc.reasons,
                )
            except cart_service.DifferentRestaurantError as exc:
                raise_mcp_error(
                    "DIFFERENT_RESTAURANT_CONFLICT",
                    str(exc),
                    current_restaurant_id=exc.current_restaurant_id,
                    current_restaurant_name=exc.current_restaurant_name,
                    requested_restaurant_id=exc.requested_restaurant_id,
                    requested_restaurant_name=exc.requested_restaurant_name,
                    requires_confirmation=True,
                )
            except cart_service.QuantityLimitError as exc:
                raise_mcp_error("QUANTITY_LIMIT_EXCEEDED", str(exc))

            return _to_mcp_cart(cart)

    @mcp.tool(
        name="view_cart",
        description=(
            "Return the authenticated user's active cart including restaurant details, "
            "dish IDs, names, quantities, unit prices, line totals, subtotal, and status."
        ),
        structured_output=True,
    )
    def view_cart() -> MCPCartResult:
        with open_db_session(session_factory) as db:
            user = get_authenticated_user(db)
            cart = cart_service.get_cart_view(db, user)
            return _to_mcp_cart(cart)
