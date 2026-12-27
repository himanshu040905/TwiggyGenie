"""Authenticated cart management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.cart import CartItemAdd, CartItemUpdate, CartOut
from app.services import cart as cart_service

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartOut)
def get_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Return the authenticated user's active cart."""
    return cart_service.get_cart_view(db, current_user)


@router.post("/items", response_model=CartOut)
def add_cart_item(
    payload: CartItemAdd,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Add a dish to the authenticated user's active cart."""
    try:
        return cart_service.add_item_to_cart(
            db,
            current_user,
            dish_id=payload.dish_id,
            quantity=payload.quantity,
            replace_cart=payload.replace_cart,
        )
    except cart_service.DishNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except cart_service.RestaurantClosedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except cart_service.DifferentRestaurantError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "DIFFERENT_RESTAURANT_CONFLICT",
                "message": str(exc),
                "current_restaurant_id": exc.current_restaurant_id,
                "current_restaurant_name": exc.current_restaurant_name,
                "requested_restaurant_id": exc.requested_restaurant_id,
                "requested_restaurant_name": exc.requested_restaurant_name,
                "requires_confirmation": True,
            },
        ) from exc
    except cart_service.SafetyPolicyViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "SAFETY_POLICY_VIOLATION",
                "message": str(exc),
                "reasons": exc.reasons,
            },
        ) from exc
    except cart_service.QuantityLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.patch("/items/{item_id}", response_model=CartOut)
def update_cart_item(
    item_id: str,
    payload: CartItemUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Update the quantity of an item in the authenticated user's active cart."""
    try:
        return cart_service.update_cart_item(
            db,
            current_user,
            item_id=item_id,
            quantity=payload.quantity,
        )
    except cart_service.CartItemNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
    except cart_service.RestaurantClosedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except cart_service.SafetyPolicyViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={
                "code": "SAFETY_POLICY_VIOLATION",
                "message": str(exc),
                "reasons": exc.reasons,
            },
        ) from exc
    except cart_service.QuantityLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


@router.delete("/items/{item_id}", response_model=CartOut)
def delete_cart_item(
    item_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Remove an item from the authenticated user's active cart."""
    try:
        return cart_service.remove_cart_item(db, current_user, item_id=item_id)
    except cart_service.CartItemNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc


@router.delete("", response_model=CartOut)
def clear_active_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Clear all items from the authenticated user's active cart."""
    return cart_service.clear_cart(db, current_user)
