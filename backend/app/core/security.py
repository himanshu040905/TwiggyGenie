"""Password hashing, JWT token handling, and FastAPI auth dependency."""

from __future__ import annotations

import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.models.user import User

logger = logging.getLogger(__name__)

_ALLOWED_JWT_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})
_MAX_BCRYPT_BYTES = 72
_DEV_EPHEMERAL_SECRET: str | None = None

# Precomputed bcrypt hash for constant-time rejection when email is not found.
_DUMMY_PASSWORD_HASH = bcrypt.hashpw(b"dummy-timing-guard", bcrypt.gensalt()).decode(
    "utf-8"
)

bearer_scheme = HTTPBearer(auto_error=False)


def _get_jwt_algorithm() -> str:
    algorithm = get_settings().jwt_algorithm
    if algorithm not in _ALLOWED_JWT_ALGORITHMS:
        raise RuntimeError(
            f"Unsupported JWT_ALGORITHM '{algorithm}'. "
            f"Allowed values: {sorted(_ALLOWED_JWT_ALGORITHMS)}."
        )
    return algorithm


def _get_jwt_secret_key() -> str:
    global _DEV_EPHEMERAL_SECRET

    settings = get_settings()
    if settings.jwt_secret_key:
        if settings.app_env.lower() == "production" and len(settings.jwt_secret_key) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY must be at least 32 characters in production."
            )
        return settings.jwt_secret_key

    if settings.app_env.lower() == "production":
        raise RuntimeError("JWT_SECRET_KEY must be configured in production.")

    if _DEV_EPHEMERAL_SECRET is None:
        _DEV_EPHEMERAL_SECRET = secrets.token_urlsafe(32)
        logger.warning(
            "JWT_SECRET_KEY is not set; using an ephemeral process-local secret for "
            "%s. Tokens will become invalid on restart. Set JWT_SECRET_KEY in .env.",
            settings.app_env,
        )
    return _DEV_EPHEMERAL_SECRET


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt."""
    encoded = password.encode("utf-8")
    if len(encoded) > _MAX_BCRYPT_BYTES:
        raise ValueError(f"Password must not exceed {_MAX_BCRYPT_BYTES} UTF-8 bytes.")
    return bcrypt.hashpw(encoded, bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    encoded = plain_password.encode("utf-8")
    if len(encoded) > _MAX_BCRYPT_BYTES:
        return False
    try:
        return bcrypt.checkpw(encoded, hashed_password.encode("utf-8"))
    except ValueError:
        return False


def verify_dummy_password(plain_password: str) -> None:
    """Run a dummy bcrypt check to reduce user-enumeration timing differences."""
    verify_password(plain_password, _DUMMY_PASSWORD_HASH)


def create_access_token(
    subject: str,
    expires_delta: timedelta | None = None,
) -> tuple[str, int]:
    """Create a signed JWT access token and return ``(token, expires_in_seconds)``."""
    settings = get_settings()
    delta = expires_delta or timedelta(
        minutes=settings.jwt_access_token_expire_minutes
    )
    now = datetime.now(UTC)
    expire = now + delta

    payload: dict[str, Any] = {
        "sub": subject,
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, _get_jwt_secret_key(), algorithm=_get_jwt_algorithm())
    return token, int(delta.total_seconds())


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a signed JWT access token."""
    payload = jwt.decode(
        token,
        _get_jwt_secret_key(),
        algorithms=[_get_jwt_algorithm()],
        options={"require": ["sub", "exp", "iat", "type"]},
    )
    if payload.get("type") != "access":
        raise InvalidTokenError("Invalid token type.")
    if not isinstance(payload.get("sub"), str) or not payload["sub"]:
        raise InvalidTokenError("Invalid token subject.")
    return payload


def _unauthorized(detail: str = "Could not validate credentials.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate the current user from a Bearer JWT access token."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _unauthorized("Authentication required.")

    try:
        payload = decode_access_token(credentials.credentials)
    except InvalidTokenError:
        raise _unauthorized("Invalid or expired access token.") from None

    user = db.get(User, payload["sub"])
    if user is None:
        raise _unauthorized("User account not found.")

    return user
