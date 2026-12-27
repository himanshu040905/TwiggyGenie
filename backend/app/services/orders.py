"""Order preview, confirmation, atomic placement, tracking, and cancellation service."""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.models.cart import Cart, CartItem
from app.models.dish import Dish
from app.models.order import Order, OrderConfirmation, OrderEvent, OrderItem
from app.models.restaurant import Restaurant
from app.models.user import User
from app.schemas.order import (
    OrderDetailOut,
    OrderEventOut,
    OrderItemOut,
    OrderPreviewItemOut,
    OrderPreviewOut,
    OrderSummaryOut,
)
from app.services import eta as eta_service
from app.services import order_simulator
from app.services import policy as policy_service

logger = logging.getLogger(__name__)


class OrderError(RuntimeError):
    """Base exception for order domain errors."""

    def __init__(self, message: str, *, code: str = "ORDER_ERROR") -> None:
        super().__init__(message)
        self.code = code


class EmptyCartError(OrderError):
    def __init__(self) -> None:
        super().__init__("Your cart is empty.", code="EMPTY_CART")


class MixedRestaurantCartError(OrderError):
    def __init__(self) -> None:
        super().__init__(
            "Cart must contain items from a single restaurant.",
            code="MIXED_RESTAURANT_CART",
        )


class OrderRestaurantClosedError(OrderError):
    def __init__(self, restaurant_name: str, restaurant_id: str) -> None:
        super().__init__(
            f"Restaurant '{restaurant_name}' ({restaurant_id}) is currently closed.",
            code="RESTAURANT_CLOSED",
        )


class OrderPolicyViolationError(OrderError):
    def __init__(self, reasons: list[str]) -> None:
        super().__init__(
            "One or more items violate your dietary or allergen safety settings.",
            code="SAFETY_POLICY_VIOLATION",
        )
        self.reasons = reasons


class OrderNotFoundError(OrderError):
    def __init__(self) -> None:
        super().__init__("Order not found.", code="ORDER_NOT_FOUND")


class ConfirmationNotFoundError(OrderError):
    def __init__(self) -> None:
        super().__init__("Confirmation ID not found.", code="CONFIRMATION_NOT_FOUND")


class ConfirmationForbiddenError(OrderError):
    def __init__(self) -> None:
        super().__init__(
            "Confirmation does not belong to the authenticated user.",
            code="CONFIRMATION_FORBIDDEN",
        )


class ConfirmationExpiredError(OrderError):
    def __init__(self) -> None:
        super().__init__(
            "Confirmation ID has expired. Please preview your order again.",
            code="CONFIRMATION_EXPIRED",
        )


class ConfirmationAlreadyUsedError(OrderError):
    def __init__(self) -> None:
        super().__init__(
            "Confirmation ID has already been used.",
            code="CONFIRMATION_ALREADY_USED",
        )


class CartChangedError(OrderError):
    def __init__(self) -> None:
        super().__init__(
            "Your cart changed since the preview was generated. Please preview again.",
            code="CART_CHANGED",
        )


class PriceChangedError(OrderError):
    def __init__(self) -> None:
        super().__init__(
            "One or more dish prices changed since preview. Please preview again.",
            code="PRICE_CHANGED",
        )


class AdditionalConfirmationRequiredError(OrderError):
    def __init__(self, total_amount: int, threshold: int) -> None:
        super().__init__(
            f"Orders above INR {threshold} require explicit additional confirmation "
            f"(order total: INR {total_amount}).",
            code="ADDITIONAL_CONFIRMATION_REQUIRED",
        )
        self.total_amount = total_amount
        self.threshold = threshold


class OrderCancellationError(OrderError):
    def __init__(self, current_status: str) -> None:
        super().__init__(
            f"Orders in status '{current_status}' cannot be cancelled.",
            code="CANNOT_CANCEL_ORDER",
        )


@dataclass(frozen=True)
class _EvaluatedCart:
    cart: Cart
    restaurant: Restaurant
    items: list[tuple[CartItem, Dish]]
    subtotal: int
    delivery_fee: int
    total_amount: int
    estimated_eta_minutes: int
    eta_source: str
    delivery_address_snapshot: str | None
    cart_hash: str
    requires_additional_confirmation: bool
    has_stale_cart_price: bool


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def compute_delivery_fee(subtotal: int) -> int:
    """Compute backend delivery fee: free at/above threshold, flat fee below."""
    settings = get_settings()
    if subtotal >= settings.free_delivery_min_inr:
        return 0
    return settings.delivery_fee_inr


def compute_cart_hash(
    *,
    user_id: str,
    restaurant_id: str,
    items: list[tuple[CartItem, Dish]],
    delivery_address_snapshot: str | None,
    subtotal: int,
    delivery_fee: int,
    total_amount: int,
) -> str:
    """Compute deterministic SHA-256 hash binding user, cart, live prices, and totals."""
    canonical_items = sorted(
        (
            {
                "dish_id": dish.id,
                "quantity": cart_item.quantity,
                "price": dish.price,
            }
            for cart_item, dish in items
        ),
        key=lambda entry: entry["dish_id"],
    )
    payload = {
        "user_id": user_id,
        "restaurant_id": restaurant_id,
        "items": canonical_items,
        "delivery_address_snapshot": delivery_address_snapshot,
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "total_amount": total_amount,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_active_cart(db: Session, user_id: str) -> Cart | None:
    stmt = (
        select(Cart)
        .where(Cart.user_id == user_id, Cart.status == "active")
        .options(
            selectinload(Cart.restaurant),
            selectinload(Cart.items).selectinload(CartItem.dish),
        )
    )
    return db.scalars(stmt).first()


def _load_order_with_details(db: Session, order_id: str, user_id: str) -> Order | None:
    stmt = (
        select(Order)
        .where(Order.id == order_id, Order.user_id == user_id)
        .options(
            selectinload(Order.restaurant),
            selectinload(Order.items),
            selectinload(Order.events),
        )
    )
    return db.scalars(stmt).first()


def _evaluate_cart_for_checkout(
    db: Session,
    user: User,
    *,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> _EvaluatedCart:
    cart = _load_active_cart(db, user.id)
    if cart is None or not cart.items:
        raise EmptyCartError()

    restaurant_ids = {item.dish.restaurant_id for item in cart.items}
    if len(restaurant_ids) != 1:
        raise MixedRestaurantCartError()

    only_restaurant_id = next(iter(restaurant_ids))
    if cart.restaurant_id and cart.restaurant_id != only_restaurant_id:
        raise MixedRestaurantCartError()

    restaurant = db.get(Restaurant, only_restaurant_id)
    if restaurant is None or not restaurant.is_open:
        name = restaurant.name if restaurant is not None else only_restaurant_id
        raise OrderRestaurantClosedError(name, only_restaurant_id)

    evaluated_items: list[tuple[CartItem, Dish]] = []
    policy_reasons: list[str] = []
    has_stale_cart_price = False
    subtotal = 0
    max_prep = 0

    for cart_item in cart.items:
        # Re-read live dish record to validate current price and safety attributes.
        live_dish = db.get(Dish, cart_item.dish_id)
        if live_dish is None:
            raise CartChangedError()

        evaluation = policy_service.evaluate_dish_safety(
            live_dish,
            dietary_preference=user.dietary_preference,
            user_allergens=user.allergens,
        )
        if not evaluation.allowed:
            policy_reasons.extend(evaluation.reasons)

        if live_dish.price != cart_item.unit_price_snapshot:
            has_stale_cart_price = True

        subtotal += cart_item.quantity * live_dish.price
        max_prep = max(max_prep, live_dish.prep_minutes)
        evaluated_items.append((cart_item, live_dish))

    if policy_reasons:
        raise OrderPolicyViolationError(policy_reasons)

    delivery_fee = compute_delivery_fee(subtotal)
    total_amount = subtotal + delivery_fee
    eta_estimate = eta_service.estimate_delivery_eta(
        max_prep,
        restaurant.lat,
        restaurant.lng,
        user_lat=user_lat,
        user_lng=user_lng,
    )
    address_snapshot = user.delivery_address
    cart_hash = compute_cart_hash(
        user_id=user.id,
        restaurant_id=restaurant.id,
        items=evaluated_items,
        delivery_address_snapshot=address_snapshot,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        total_amount=total_amount,
    )
    settings = get_settings()
    requires_additional = total_amount > settings.high_value_order_threshold_inr

    return _EvaluatedCart(
        cart=cart,
        restaurant=restaurant,
        items=evaluated_items,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        total_amount=total_amount,
        estimated_eta_minutes=eta_estimate.eta_minutes,
        eta_source=eta_estimate.source,
        delivery_address_snapshot=address_snapshot,
        cart_hash=cart_hash,
        requires_additional_confirmation=requires_additional,
        has_stale_cart_price=has_stale_cart_price,
    )


def create_order_preview(
    db: Session,
    user: User,
    *,
    user_lat: float | None = None,
    user_lng: float | None = None,
) -> OrderPreviewOut:
    """Validate the cart and persist an expiring single-use OrderConfirmation."""
    evaluated = _evaluate_cart_for_checkout(
        db,
        user,
        user_lat=user_lat,
        user_lng=user_lng,
    )
    settings = get_settings()
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.order_confirmation_ttl_minutes)
    confirmation_id = secrets.token_urlsafe(32)

    confirmation = OrderConfirmation(
        confirmation_id=confirmation_id,
        user_id=user.id,
        restaurant_id=evaluated.restaurant.id,
        cart_hash=evaluated.cart_hash,
        subtotal_snapshot=evaluated.subtotal,
        delivery_fee_snapshot=evaluated.delivery_fee,
        total_amount_snapshot=evaluated.total_amount,
        requires_additional_confirmation=evaluated.requires_additional_confirmation,
        delivery_address_snapshot=evaluated.delivery_address_snapshot,
        estimated_eta_minutes=evaluated.estimated_eta_minutes,
        eta_source=evaluated.eta_source,
        expires_at=expires_at,
        created_at=now,
    )
    db.add(confirmation)
    db.commit()

    preview_items = [
        OrderPreviewItemOut(
            dish_id=dish.id,
            dish_name=dish.name,
            veg_type=dish.veg_type,
            jain_friendly=dish.jain_friendly,
            allergens=list(dish.allergens) if isinstance(dish.allergens, list) else [],
            quantity=cart_item.quantity,
            unit_price=dish.price,
            line_total=cart_item.quantity * dish.price,
        )
        for cart_item, dish in evaluated.items
    ]

    additional_reason = None
    if evaluated.requires_additional_confirmation:
        additional_reason = (
            f"Order total (INR {evaluated.total_amount}) exceeds "
            f"INR {settings.high_value_order_threshold_inr}. "
            "Explicit additional_confirmation=true is required to place this order."
        )

    logger.info(
        "Created order preview confirmation (user=%s, restaurant=%s, total=%d, high_value=%s).",
        user.id,
        evaluated.restaurant.id,
        evaluated.total_amount,
        evaluated.requires_additional_confirmation,
    )
    return OrderPreviewOut(
        confirmation_id=confirmation_id,
        expires_at=expires_at,
        restaurant_id=evaluated.restaurant.id,
        restaurant_name=evaluated.restaurant.name,
        delivery_address_snapshot=evaluated.delivery_address_snapshot,
        subtotal=evaluated.subtotal,
        delivery_fee=evaluated.delivery_fee,
        total_amount=evaluated.total_amount,
        estimated_eta_minutes=evaluated.estimated_eta_minutes,
        eta_source=evaluated.eta_source,
        requires_additional_confirmation=evaluated.requires_additional_confirmation,
        additional_confirmation_reason=additional_reason,
        items=preview_items,
    )


def _serialize_order_summary(order: Order) -> OrderSummaryOut:
    item_count = sum(item.quantity for item in order.items)
    restaurant_name = order.restaurant.name if order.restaurant is not None else order.restaurant_id
    return OrderSummaryOut(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant_name,
        status=order.status,  # type: ignore[arg-type]
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        total_amount=order.total_amount,
        delivery_address_snapshot=order.delivery_address_snapshot,
        estimated_eta_minutes=order.estimated_eta_minutes,
        eta_source=order.eta_source,
        item_count=item_count,
        created_at=_as_utc(order.created_at),
        updated_at=_as_utc(order.updated_at),
    )


def _serialize_order_detail(order: Order) -> OrderDetailOut:
    summary = _serialize_order_summary(order)
    return OrderDetailOut(
        **summary.model_dump(),
        items=[OrderItemOut.model_validate(item) for item in order.items],
        events=[
            OrderEventOut(
                id=event.id,
                previous_status=event.previous_status,  # type: ignore[arg-type]
                new_status=event.new_status,  # type: ignore[arg-type]
                description=event.description,
                created_at=_as_utc(event.created_at),
            )
            for event in order.events
        ],
    )


def place_order(
    db: Session,
    user: User,
    *,
    confirmation_id: str,
    additional_confirmation: bool = False,
) -> OrderDetailOut:
    """Atomically verify confirmation, re-check cart/prices/policy, and place order."""
    now = datetime.now(UTC)

    # Lock confirmation row on PostgreSQL; SQLite uses atomic conditional UPDATE below.
    conf_stmt = select(OrderConfirmation).where(
        OrderConfirmation.confirmation_id == confirmation_id
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        conf_stmt = conf_stmt.with_for_update()

    confirmation = db.scalars(conf_stmt).first()
    if confirmation is None:
        raise ConfirmationNotFoundError()

    if confirmation.user_id != user.id:
        raise ConfirmationForbiddenError()

    if confirmation.used_at is not None:
        raise ConfirmationAlreadyUsedError()

    if _as_utc(confirmation.expires_at) <= now:
        raise ConfirmationExpiredError()

    evaluated = _evaluate_cart_for_checkout(db, user)

    if evaluated.cart_hash != confirmation.cart_hash:
        if evaluated.has_stale_cart_price:
            raise PriceChangedError()
        raise CartChangedError()

    settings = get_settings()
    needs_extra = (
        confirmation.requires_additional_confirmation
        or evaluated.total_amount > settings.high_value_order_threshold_inr
    )
    if needs_extra and not additional_confirmation:
        raise AdditionalConfirmationRequiredError(
            total_amount=evaluated.total_amount,
            threshold=settings.high_value_order_threshold_inr,
        )

    try:
        # Atomically claim the confirmation so replays/races allow at most one winner.
        # Pass synchronize_session=False because SQLite returns offset-naive UTC datetimes
        # while `now` is timezone-aware UTC (evaluator cannot compare them in Python).
        compare_now = (
            now.replace(tzinfo=None)
            if db.bind is not None and db.bind.dialect.name == "sqlite"
            else now
        )
        claim_result = db.execute(
            update(OrderConfirmation)
            .where(
                OrderConfirmation.confirmation_id == confirmation_id,
                OrderConfirmation.user_id == user.id,
                OrderConfirmation.used_at.is_(None),
                OrderConfirmation.expires_at > compare_now,
            )
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        )
        if claim_result.rowcount != 1:
            db.rollback()
            raise ConfirmationAlreadyUsedError()

        order = Order(
            user_id=user.id,
            restaurant_id=evaluated.restaurant.id,
            status="PLACED",
            subtotal=evaluated.subtotal,
            delivery_fee=evaluated.delivery_fee,
            total_amount=evaluated.total_amount,
            delivery_address_snapshot=evaluated.delivery_address_snapshot,
            estimated_eta_minutes=confirmation.estimated_eta_minutes,
            eta_source=confirmation.eta_source,
            created_at=now,
            updated_at=now,
        )
        db.add(order)
        db.flush()

        for cart_item, dish in evaluated.items:
            db.add(
                OrderItem(
                    order_id=order.id,
                    dish_id=dish.id,
                    dish_name_snapshot=dish.name,
                    quantity=cart_item.quantity,
                    unit_price_snapshot=dish.price,
                    line_total=cart_item.quantity * dish.price,
                )
            )

        db.add(
            OrderEvent(
                order_id=order.id,
                previous_status=None,
                new_status="PLACED",
                description="Order placed successfully.",
                created_at=now,
            )
        )

        # Clear cart only inside the same transaction after order creation succeeds.
        for cart_item in list(evaluated.cart.items):
            db.delete(cart_item)
        evaluated.cart.restaurant_id = None

        db.commit()
    except OrderError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to place order atomically; rolled back.")
        raise

    created = _load_order_with_details(db, order.id, user.id)
    assert created is not None
    logger.info(
        "Placed order %s (user=%s, restaurant=%s, total=%d).",
        created.id,
        user.id,
        created.restaurant_id,
        created.total_amount,
    )
    return _serialize_order_detail(created)


def list_user_orders(db: Session, user: User) -> list[OrderSummaryOut]:
    """Return all orders belonging to the authenticated user, newest first."""
    stmt = (
        select(Order)
        .where(Order.user_id == user.id)
        .options(selectinload(Order.restaurant), selectinload(Order.items))
        .order_by(Order.created_at.desc(), Order.id.desc())
    )
    orders = list(db.scalars(stmt).all())
    return [_serialize_order_summary(order) for order in orders]


def get_user_order_detail(db: Session, user: User, order_id: str) -> OrderDetailOut:
    """Return full order details and event history for an owned order."""
    order = _load_order_with_details(db, order_id, user.id)
    if order is None:
        raise OrderNotFoundError()
    return _serialize_order_detail(order)


def cancel_user_order(
    db: Session,
    user: User,
    order_id: str,
    *,
    reason: str | None = None,
) -> OrderDetailOut:
    """Cancel an owned order if it is still in a cancellable early state."""
    order = _load_order_with_details(db, order_id, user.id)
    if order is None:
        raise OrderNotFoundError()

    if order.status not in order_simulator.CANCELLABLE_STATUSES:
        raise OrderCancellationError(order.status)

    description = reason.strip() if reason and reason.strip() else "Order cancelled by user."
    order_simulator.transition_order_status(
        db,
        order,
        "CANCELLED",
        description=description,
    )
    updated = _load_order_with_details(db, order.id, user.id)
    assert updated is not None
    return _serialize_order_detail(updated)


def advance_user_order(db: Session, user: User, order_id: str) -> OrderDetailOut:
    """Advance an owned order one step forward via the deterministic simulator."""
    order = _load_order_with_details(db, order_id, user.id)
    if order is None:
        raise OrderNotFoundError()

    order_simulator.advance_order(db, order)
    updated = _load_order_with_details(db, order.id, user.id)
    assert updated is not None
    return _serialize_order_detail(updated)
