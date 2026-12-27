"""MCP Bearer JWT token verifier reusing Twiggy Genie's existing JWT logic."""

from __future__ import annotations

import logging

from jwt import InvalidTokenError
from mcp.server.auth.provider import AccessToken, TokenVerifier

from app.core.security import decode_access_token
from app.mcp.context import SessionFactory, open_db_session
from app.models.user import User

logger = logging.getLogger(__name__)


class TwiggyBearerTokenVerifier(TokenVerifier):
    """Validates ``Authorization: Bearer <JWT>`` headers for every MCP request."""

    def __init__(self, session_factory: SessionFactory | None = None) -> None:
        self._session_factory = session_factory

    async def verify_token(self, token: str) -> AccessToken | None:
        """Verify JWT signature, expiry, claims, and user existence."""
        try:
            payload = decode_access_token(token)
        except InvalidTokenError:
            logger.info("Rejected MCP request with invalid or expired JWT.")
            return None
        except Exception:
            logger.exception("Unexpected error during MCP JWT verification.")
            return None

        user_id = payload.get("sub")
        if not isinstance(user_id, str) or not user_id:
            return None

        with open_db_session(self._session_factory) as db:
            user = db.get(User, user_id)
            if user is None:
                logger.info("Rejected MCP token for nonexistent user.")
                return None

        exp = payload.get("exp")
        expires_at = int(exp) if isinstance(exp, (int, float)) else None

        return AccessToken(
            token=token,
            client_id=user_id,
            scopes=["mcp"],
            expires_at=expires_at,
            subject=user_id,
        )
