"""User and profile ORM model."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class User(Base):
    """Represents an authenticated Twiggy Genie user and dietary profile.

    Dietary preference (``veg``, ``jain``, ``eggetarian``, ``nonveg``) and
    ``allergens`` (JSON list of strings) are stored separately so downstream
    filtering and safety checks never conflate them.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            "dietary_preference IN ('veg', 'jain', 'eggetarian', 'nonveg')",
            name="ck_users_dietary_preference",
        ),
        CheckConstraint(
            "default_budget_inr > 0",
            name="ck_users_default_budget_inr",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36),
        primary_key=True,
        default=lambda: str(uuid.uuid4()),
    )
    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
        index=True,
    )
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    city: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    delivery_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    dietary_preference: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="veg",
    )
    allergens: Mapped[list[str]] = mapped_column(
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=False,
        default=list,
    )
    default_budget_inr: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=500,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    def __repr__(self) -> str:
        return f"<User id={self.id!r} email={self.email!r} city={self.city!r}>"
