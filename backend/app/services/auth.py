"""Service layer for user registration, authentication, and profile updates."""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    hash_password,
    verify_dummy_password,
    verify_password,
)
from app.models.user import User
from app.schemas.user import UserRegister, UserUpdate

logger = logging.getLogger(__name__)


class EmailAlreadyRegisteredError(RuntimeError):
    """Raised when attempting to register with an email that already exists."""


def normalize_email(email: str) -> str:
    return email.strip().lower()


def get_user_by_email(db: Session, email: str) -> User | None:
    """Look up a user by normalized email address."""
    stmt = select(User).where(User.email == normalize_email(email))
    return db.scalars(stmt).first()


def register_user(db: Session, payload: UserRegister) -> User:
    """Create a new user with a securely hashed password."""
    email = normalize_email(str(payload.email))
    if get_user_by_email(db, email) is not None:
        raise EmailAlreadyRegisteredError(f"Email '{email}' is already registered.")

    user = User(
        email=email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
        city=payload.city,
        delivery_address=payload.delivery_address,
        dietary_preference=payload.dietary_preference,
        allergens=list(payload.allergens),
        default_budget_inr=payload.default_budget_inr,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise EmailAlreadyRegisteredError(
            f"Email '{email}' is already registered."
        ) from exc

    db.refresh(user)
    logger.info("Registered new user account (id=%s, city=%s).", user.id, user.city)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    """Return the user if email and password match; otherwise return None."""
    user = get_user_by_email(db, email)
    if user is None:
        verify_dummy_password(password)
        return None

    if not verify_password(password, user.hashed_password):
        return None

    return user


def update_user_profile(db: Session, user: User, payload: UserUpdate) -> User:
    """Update only explicitly provided profile fields for the authenticated user."""
    updates = payload.model_dump(exclude_unset=True)
    if "allergens" in updates and updates["allergens"] is not None:
        updates["allergens"] = list(updates["allergens"])

    for field_name, value in updates.items():
        setattr(user, field_name, value)

    db.add(user)
    db.commit()
    db.refresh(user)
    logger.info("Updated user profile (id=%s, fields=%s).", user.id, sorted(updates))
    return user
