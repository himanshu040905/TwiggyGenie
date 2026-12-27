"""Request-scoped MCP execution context helpers.

Uses the MCP SDK's per-task ``ContextVar`` access token storage instead of any
global mutable user variable, guaranteeing strict isolation between concurrent
requests and sessions.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy.orm import Session

from app.core import database
from app.models.user import User

SessionFactory = Callable[[], Session]


@contextmanager
def open_db_session(
    session_factory: SessionFactory | None = None,
) -> Generator[Session, None, None]:
    """Open a short-lived database session for a single MCP operation."""
    factory = session_factory or database.SessionLocal
    db = factory()
    try:
        yield db
    finally:
        db.close()


def get_authenticated_user(db: Session) -> User:
    """Resolve the current authenticated User strictly from the request JWT context.

    Never reads user IDs from tool arguments or global mutable state.
    """
    access_token = get_access_token()
    if access_token is None or not access_token.subject:
        raise ToolError("Authentication required: missing verified bearer token.")

    user = db.get(User, access_token.subject)
    if user is None:
        raise ToolError("Authentication failed: user account not found.")

    return user
