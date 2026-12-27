"""Authenticated cart management service with dietary, allergen, and price safety."""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.models.cart import Cart, CartItem
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.models.user import User
from app.schemas.cart import CartItemOut, CartOut
from app.services import policy as policy_service

logger = logging.getLogger(__name__)

_MAX_ITEM_QUANTITY = 50


class CartError(RuntimeError):
    """Base exception for cart business-rule errors."""


class DishNotFoundError(CartError):
    """Raised when the requested dish does not exist."""


class CartItemNotFoundError(CartError):
    """Raised when a cart item does not exist in the authenticated user's cart."""


class RestaurantClosedError(CartError):
    """Raised when attempting to add or keep items from a closed restaurant."""


class SafetyPolicyViolationError(CartError):
    """Raised when a dish violates the user's dietary or allergen safety policy."""

    def __init__(self, message: str, reasons: list[str]) -> None:
        super().__init__(message)
        self.reasons = reasons


class DifferentRestaurantError(CartError):
    """Raised when adding a dish from a different restaurant without confirmation."""

    def __init__(
        self,
        *,
        current_restaurant_id: str,
        current_restaurant_name: str,
        requested_restaurant_id: str,
        requested_restaurant_name: str,
    ) -> None:
        super().__init__(
            f"Your cart currently contains items from '{current_restaurant_name}' "
            f"({current_restaurant_id}). Confirm clearing the cart to add items from "
            f"'{requested_restaurant_name}' ({requested_restaurant_id})."
        )
        self.current_restaurant_id = current_restaurant_id
        self.current_restaurant_name = current_restaurant_name
        self.requested_restaurant_id = requested_restaurant_id
        self.requested_restaurant_name = requested_restaurant_name


class QuantityLimitError(CartError):
    """Raised when a cart item's combined quantity exceeds allowed bounds."""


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


def get_or_create_active_cart(db: Session, user: User) -> Cart:
    """Return the user's active cart, creating one if it does not exist."""
    cart = _load_active_cart(db, user.id)
    if cart is not None:
        return cart

    cart = Cart(user_id=user.id, status="active")
    db.add(cart)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = _load_active_cart(db, user.id)
        if existing is not None:
            return existing
        raise

    loaded = _load_active_cart(db, user.id)
    assert loaded is not None
    return loaded


def _serialize_cart(cart: Cart) -> CartOut:
    items_out: list[CartItemOut] = []
    subtotal = 0
    item_count = 0

    for item in cart.items:
        line_subtotal = item.quantity * item.unit_price_snapshot
        subtotal += line_subtotal
        item_count += item.quantity
        items_out.append(
            CartItemOut(
                id=item.id,
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                veg_type=item.dish.veg_type,
                jain_friendly=item.dish.jain_friendly,
                allergens=list(item.dish.allergens) if isinstance(item.dish.allergens, list) else [],
                quantity=item.quantity,
                unit_price_snapshot=item.unit_price_snapshot,
                line_subtotal=line_subtotal,
            )
        )

    restaurant_name = cart.restaurant.name if cart.restaurant is not None else None
    return CartOut(
        id=cart.id,
        user_id=cart.user_id,
        restaurant_id=cart.restaurant_id,
        restaurant_name=restaurant_name,
        status=cart.status,
        item_count=item_count,
        subtotal=subtotal,
        items=items_out,
        updated_at=cart.updated_at,
    )


def _validate_dish_for_user(dish: Dish | None, restaurant: Restaurant | None, user: User) -> tuple[Dish, Restaurant]:
    if dish is None:
        raise DishNotFoundError("Dish not found.")

    if restaurant is None:
        raise DishNotFoundError("Restaurant for dish not found.")

    if not restaurant.is_open:
        raise RestaurantClosedError(
            f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed."
        )

    evaluation = policy_service.evaluate_dish_safety(
        dish,
        dietary_preference=user.dietary_preference,
        user_allergens=user.allergens,
    )
    if not evaluation.allowed:
        raise SafetyPolicyViolationError(
            "Dish does not meet your dietary or allergen safety settings.",
            reasons=evaluation.reasons,
        )

    return dish, restaurant


def get_cart_view(db: Session, user: User) -> CartOut:
    """Return the authenticated user's active cart with backend-computed subtotal."""
    cart = get_or_create_active_cart(db, user)
    return _serialize_cart(cart)


def add_item_to_cart(
    db: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int,
    replace_cart: bool = False,
) -> CartOut:
    """Validate and add a dish to the authenticated user's active cart."""
    dish = db.get(Dish, dish_id)
    restaurant = db.get(Restaurant, dish.restaurant_id) if dish is not None else None
    dish, restaurant = _validate_dish_for_user(dish, restaurant, user)

    cart = get_or_create_active_cart(db, user)

    # Prevent mixing dishes from different restaurants without explicit confirmation.
    if cart.items and cart.restaurant_id and cart.restaurant_id != restaurant.id:
        current_name = cart.restaurant.name if cart.restaurant is not None else cart.restaurant_id
        if not replace_cart:
            raise DifferentRestaurantError(
                current_restaurant_id=cart.restaurant_id,
                current_restaurant_name=current_name,
                requested_restaurant_id=restaurant.id,
                requested_restaurant_name=restaurant.name,
            )

        logger.info(
            "Clearing cart %s to switch restaurant from %s to %s (user=%s).",
            cart.id,
            cart.restaurant_id,
            restaurant.id,
            user.id,
        )
        for existing_item in list(cart.items):
            db.delete(existing_item)
        cart.items.clear()
        cart.restaurant_id = restaurant.id
        db.flush()

    if not cart.items:
        cart.restaurant_id = restaurant.id

    existing = next((item for item in cart.items if item.dish_id == dish.id), None)
    if existing is not None:
        new_quantity = existing.quantity + quantity
        if new_quantity > _MAX_ITEM_QUANTITY:
            raise QuantityLimitError(
                f"Quantity for '{dish.name}' cannot exceed {_MAX_ITEM_QUANTITY}."
            )
        existing.quantity = new_quantity
        existing.unit_price_snapshot = dish.price
    else:
        if quantity > _MAX_ITEM_QUANTITY:
            raise QuantityLimitError(
                f"Quantity for '{dish.name}' cannot exceed {_MAX_ITEM_QUANTITY}."
            )
        cart_item = CartItem(
            cart_id=cart.id,
            dish_id=dish.id,
            quantity=quantity,
            unit_price_snapshot=dish.price,
        )
        db.add(cart_item)

    db.commit()
    refreshed = _load_active_cart(db, user.id)
    assert refreshed is not None
    return _serialize_cart(refreshed)


def update_cart_item(
    db: Session,
    user: User,
    *,
    item_id: str,
    quantity: int,
) -> CartOut:
    """Update quantity for an item in the authenticated user's active cart."""
    cart = get_or_create_active_cart(db, user)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise CartItemNotFoundError("Cart item not found.")

    restaurant = db.get(Restaurant, item.dish.restaurant_id)
    _validate_dish_for_user(item.dish, restaurant, user)

    if quantity > _MAX_ITEM_QUANTITY:
        raise QuantityLimitError(
            f"Quantity for '{item.dish.name}' cannot exceed {_MAX_ITEM_QUANTITY}."
        )
    item.quantity = quantity
    db.commit()
    refreshed = _load_active_cart(db, user.id)
    assert refreshed is not None
    return _serialize_cart(refreshed)


def remove_cart_item(db: Session, user: User, *, item_id: str) -> CartOut:
    """Remove a single item from the authenticated user's active cart."""
    cart = get_or_create_active_cart(db, user)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise CartItemNotFoundError("Cart item not found.")

    db.delete(item)
    db.flush()

    remaining = [i for i in cart.items if i.id != item_id]
    if not remaining:
        cart.restaurant_id = None

    db.commit()
    refreshed = _load_active_cart(db, user.id)
    assert refreshed is not None
    return _serialize_cart(refreshed)


def clear_cart(db: Session, user: User) -> CartOut:
    """Remove all items from the authenticated user's active cart."""
    cart = get_or_create_active_cart(db, user)
    for item in list(cart.items):
        db.delete(item)
    cart.restaurant_id = None
    db.commit()
    refreshed = _load_active_cart(db, user.id)
    assert refreshed is not None
    return _serialize_cart(refreshed)
