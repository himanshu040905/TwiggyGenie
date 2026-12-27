"""Order MCP tools: ``preview_order``, ``place_order``, ``track_order``, ``cancel_order``."""

from __future__ import annotations

from mcp.server import MCPServer

from app.mcp.context import SessionFactory, get_authenticated_user, open_db_session
from app.mcp.schemas import (
    MCPOrderEventResult,
    MCPOrderItemResult,
    MCPOrderPreviewItemResult,
    MCPOrderPreviewResult,
    MCPOrderResult,
    raise_mcp_error,
)
from app.schemas.order import OrderDetailOut
from app.services import orders as order_service


def _to_mcp_order(order: OrderDetailOut) -> MCPOrderResult:
    return MCPOrderResult(
        order_id=order.id,
        status=order.status,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant_name,
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        total_amount=order.total_amount,
        delivery_address_snapshot=order.delivery_address_snapshot,
        estimated_eta_minutes=order.estimated_eta_minutes,
        eta_source=order.eta_source,
        created_at=order.created_at,
        updated_at=order.updated_at,
        items=[
            MCPOrderItemResult(
                dish_id=item.dish_id,
                dish_name=item.dish_name_snapshot,
                quantity=item.quantity,
                unit_price=item.unit_price_snapshot,
                line_total=item.line_total,
            )
            for item in order.items
        ],
        events=[
            MCPOrderEventResult(
                previous_status=event.previous_status,
                new_status=event.new_status,
                description=event.description,
                created_at=event.created_at,
            )
            for event in order.events
        ],
    )


def _raise_order_error(exc: order_service.OrderError) -> None:
    if isinstance(exc, order_service.OrderPolicyViolationError):
        raise_mcp_error(exc.code, str(exc), reasons=exc.reasons)
    if isinstance(exc, order_service.AdditionalConfirmationRequiredError):
        raise_mcp_error(
            exc.code,
            str(exc),
            total_amount=exc.total_amount,
            threshold=exc.threshold,
            requires_additional_confirmation=True,
        )
    raise_mcp_error(exc.code, str(exc))


def register_order_tools(
    mcp: MCPServer,
    session_factory: SessionFactory | None = None,
) -> None:
    """Register order preview, placement, tracking, and cancellation MCP tools."""

    @mcp.tool(
        name="preview_order",
        description=(
            "Validate the authenticated user's cart, calculate subtotal, delivery fee, "
            "final total, and ETA, and return a single-use 5-minute confirmation_id. "
            "Flags orders above INR 2,000 as requiring additional confirmation. Does "
            "NOT place an order."
        ),
        structured_output=True,
    )
    def preview_order() -> MCPOrderPreviewResult:
        with open_db_session(session_factory) as db:
            user = get_authenticated_user(db)
            try:
                preview = order_service.create_order_preview(db, user)
            except order_service.OrderError as exc:
                _raise_order_error(exc)

            return MCPOrderPreviewResult(
                confirmation_id=preview.confirmation_id,
                expires_at=preview.expires_at,
                restaurant_id=preview.restaurant_id,
                restaurant_name=preview.restaurant_name,
                delivery_address_snapshot=preview.delivery_address_snapshot,
                subtotal=preview.subtotal,
                delivery_fee=preview.delivery_fee,
                total_amount=preview.total_amount,
                estimated_eta_minutes=preview.estimated_eta_minutes,
                eta_source=preview.eta_source,
                requires_additional_confirmation=preview.requires_additional_confirmation,
                additional_confirmation_reason=preview.additional_confirmation_reason,
                items=[
                    MCPOrderPreviewItemResult(
                        dish_id=item.dish_id,
                        dish_name=item.dish_name,
                        veg_type=item.veg_type,
                        jain_friendly=item.jain_friendly,
                        allergens=list(item.allergens),
                        quantity=item.quantity,
                        unit_price=item.unit_price,
                        line_total=item.line_total,
                    )
                    for item in preview.items
                ],
            )

    @mcp.tool(
        name="place_order",
        description=(
            "Atomically place an order using an unexpired, unused confirmation_id "
            "from preview_order. Only call after explicit user confirmation. Set "
            "high_value_confirmed=true only after explicit user approval for orders "
            "exceeding INR 2,000."
        ),
        structured_output=True,
    )
    def place_order(
        confirmation_id: str,
        high_value_confirmed: bool = False,
    ) -> MCPOrderResult:
        if not confirmation_id or not confirmation_id.strip():
            raise_mcp_error("VALIDATION_ERROR", "confirmation_id is required.")

        with open_db_session(session_factory) as db:
            user = get_authenticated_user(db)
            try:
                order = order_service.place_order(
                    db,
                    user,
                    confirmation_id=confirmation_id.strip(),
                    additional_confirmation=high_value_confirmed,
                )
            except order_service.OrderError as exc:
                _raise_order_error(exc)

            return _to_mcp_order(order)

    @mcp.tool(
        name="track_order",
        description=(
            "Track an order belonging to the authenticated user. Returns current "
            "status, restaurant, items, total, ETA, creation time, and event history."
        ),
        structured_output=True,
    )
    def track_order(order_id: str) -> MCPOrderResult:
        if not order_id or not order_id.strip():
            raise_mcp_error("VALIDATION_ERROR", "order_id is required.")

        with open_db_session(session_factory) as db:
            user = get_authenticated_user(db)
            try:
                order = order_service.get_user_order_detail(db, user, order_id.strip())
            except order_service.OrderError as exc:
                _raise_order_error(exc)

            return _to_mcp_order(order)

    @mcp.tool(
        name="cancel_order",
        description=(
            "Cancel an order belonging to the authenticated user if it is still in a "
            "cancellable early state (PLACED or ACCEPTED). Returns a clear error when "
            "cancellation is no longer permitted."
        ),
        structured_output=True,
    )
    def cancel_order(order_id: str) -> MCPOrderResult:
        if not order_id or not order_id.strip():
            raise_mcp_error("VALIDATION_ERROR", "order_id is required.")

        with open_db_session(session_factory) as db:
            user = get_authenticated_user(db)
            try:
                order = order_service.cancel_user_order(db, user, order_id.strip())
            except order_service.OrderError as exc:
                _raise_order_error(exc)

            return _to_mcp_order(order)
