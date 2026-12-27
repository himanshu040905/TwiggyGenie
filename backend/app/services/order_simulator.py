"""Deterministic order lifecycle state machine and simulator.

Lifecycle:
    PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED

Cancellation is permitted only in early states (``PLACED``, ``ACCEPTED``).
Backward transitions and transitions out of terminal states (``DELIVERED``,
``CANCELLED``) are strictly rejected.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.models.order import Order, OrderEvent
from app.models.restaurant import Restaurant

logger = logging.getLogger(__name__)

NEXT_SIMULATED_STATUS: dict[str, str] = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}

VALID_TRANSITIONS: dict[str, frozenset[str]] = {
    "PLACED": frozenset({"ACCEPTED", "CANCELLED"}),
    "ACCEPTED": frozenset({"PREPARING", "CANCELLED"}),
    "PREPARING": frozenset({"OUT_FOR_DELIVERY"}),
    "OUT_FOR_DELIVERY": frozenset({"DELIVERED"}),
    "DELIVERED": frozenset(),
    "CANCELLED": frozenset(),
}

CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED"})

_DEFAULT_DESCRIPTIONS: dict[str, str] = {
    "ACCEPTED": "Restaurant accepted the order.",
    "PREPARING": "Kitchen started preparing the order.",
    "OUT_FOR_DELIVERY": "Delivery partner picked up the order.",
    "DELIVERED": "Order delivered successfully.",
    "CANCELLED": "Order cancelled.",
}


class InvalidOrderTransitionError(RuntimeError):
    """Raised when an order status transition violates the lifecycle rules."""

    def __init__(self, current_status: str, target_status: str, reason: str | None = None) -> None:
        message = reason or (
            f"Invalid order transition from '{current_status}' to '{target_status}'."
        )
        super().__init__(message)
        self.current_status = current_status
        self.target_status = target_status


def transition_order_status(
    db: Session,
    order: Order,
    target_status: str,
    *,
    description: str | None = None,
) -> Order:
    """Validate and apply an order status transition, recording an OrderEvent."""
    current_status = order.status
    allowed = VALID_TRANSITIONS.get(current_status, frozenset())

    if target_status not in allowed:
        raise InvalidOrderTransitionError(current_status, target_status)

    if current_status == "PLACED" and target_status == "ACCEPTED":
        restaurant = db.get(Restaurant, order.restaurant_id)
        if restaurant is None or not restaurant.is_open:
            raise InvalidOrderTransitionError(
                current_status,
                target_status,
                reason="Closed restaurants cannot accept orders.",
            )

    now = datetime.now(UTC)
    order.status = target_status
    order.updated_at = now

    event = OrderEvent(
        order_id=order.id,
        previous_status=current_status,
        new_status=target_status,
        description=description or _DEFAULT_DESCRIPTIONS.get(target_status),
        created_at=now,
    )
    db.add(event)
    db.commit()
    db.refresh(order)

    logger.info(
        "Order %s transitioned %s -> %s",
        order.id,
        current_status,
        target_status,
    )
    return order


def advance_order(
    db: Session,
    order: Order,
    *,
    description: str | None = None,
) -> Order:
    """Advance an order to its next deterministic lifecycle state."""
    next_status = NEXT_SIMULATED_STATUS.get(order.status)
    if next_status is None:
        raise InvalidOrderTransitionError(
            order.status,
            "<NEXT>",
            reason=f"Order in terminal state '{order.status}' cannot be advanced.",
        )

    return transition_order_status(
        db,
        order,
        next_status,
        description=description,
    )
