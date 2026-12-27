"""Authenticated order preview, placement, tracking, cancellation, and dev simulator routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.order import (
    OrderCancelRequest,
    OrderDetailOut,
    OrderPlaceRequest,
    OrderPreviewOut,
    OrderPreviewRequest,
    OrderSummaryOut,
)
from app.services import order_simulator
from app.services import orders as order_service

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview", response_model=OrderPreviewOut)
def preview_order(
    payload: OrderPreviewRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewOut:
    """Validate cart and issue a 5-minute single-use confirmation ID."""
    user_lat = payload.user_lat if payload else None
    user_lng = payload.user_lng if payload else None

    try:
        return order_service.create_order_preview(
            db,
            current_user,
            user_lat=user_lat,
            user_lng=user_lng,
        )
    except order_service.EmptyCartError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except (
        order_service.MixedRestaurantCartError,
        order_service.OrderRestaurantClosedError,
    ) as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except order_service.OrderPolicyViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code, "message": str(exc), "reasons": exc.reasons},
        ) from exc
    except order_service.CartChangedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc


@router.post(
    "/place",
    response_model=OrderDetailOut,
    status_code=status.HTTP_201_CREATED,
)
def place_order(
    payload: OrderPlaceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderDetailOut:
    """Atomically place an order from a valid, unused confirmation ID."""
    try:
        return order_service.place_order(
            db,
            current_user,
            confirmation_id=payload.confirmation_id,
            additional_confirmation=payload.additional_confirmation,
        )
    except order_service.ConfirmationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except order_service.ConfirmationForbiddenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except order_service.EmptyCartError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except order_service.OrderPolicyViolationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"code": exc.code, "message": str(exc), "reasons": exc.reasons},
        ) from exc
    except order_service.AdditionalConfirmationRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": exc.code,
                "message": str(exc),
                "total_amount": exc.total_amount,
                "threshold": exc.threshold,
                "requires_additional_confirmation": True,
            },
        ) from exc
    except order_service.OrderError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc


@router.get("", response_model=list[OrderSummaryOut])
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderSummaryOut]:
    """Return all orders belonging to the authenticated user."""
    return order_service.list_user_orders(db, current_user)


@router.get("/{order_id}", response_model=OrderDetailOut)
def get_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderDetailOut:
    """Return order details and event history for an owned order."""
    try:
        return order_service.get_user_order_detail(db, current_user, order_id)
    except order_service.OrderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc


@router.post("/{order_id}/cancel", response_model=OrderDetailOut)
def cancel_order(
    order_id: str,
    payload: OrderCancelRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderDetailOut:
    """Cancel an owned order if it is still in an early cancellable state."""
    reason = payload.reason if payload else None
    try:
        return order_service.cancel_user_order(db, current_user, order_id, reason=reason)
    except order_service.OrderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except order_service.OrderCancellationError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc


@router.post("/{order_id}/advance", response_model=OrderDetailOut)
def advance_order_status(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderDetailOut:
    """Development-only endpoint to advance an owned order one simulated step."""
    settings = get_settings()
    if settings.app_env.lower() == "production" or not settings.enable_order_simulator:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order simulator endpoint is disabled.",
        )

    try:
        return order_service.advance_user_order(db, current_user, order_id)
    except order_service.OrderNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": exc.code, "message": str(exc)},
        ) from exc
    except order_simulator.InvalidOrderTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "INVALID_TRANSITION", "message": str(exc)},
        ) from exc
