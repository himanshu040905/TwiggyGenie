"""FastAPI application entrypoint for Twiggy Genie backend."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.routing import Route

from app.api.routes import auth, cart, chat, eval as eval_routes, health, menu, orders, restaurants, users
from app.core.config import configure_logging, get_settings
from app.core.database import init_db
from app.mcp.context import SessionFactory
from app.mcp.server import build_mcp_server

settings = get_settings()
configure_logging(settings.log_level)
logger = logging.getLogger(__name__)


def create_app(
    *,
    mcp_session_factory: SessionFactory | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance with mounted MCP server."""
    mcp_server, mcp_app = build_mcp_server(session_factory=mcp_session_factory)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        """Initialize DB schema and MCP Streamable HTTP session manager lifecycle."""
        logger.info(
            "Starting %s v%s (env=%s)",
            settings.app_name,
            settings.app_version,
            settings.app_env,
        )
        init_db()
        async with mcp_server.session_manager.run():
            yield
        logger.info("Shutting down %s", settings.app_name)

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        debug=settings.debug,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    application.include_router(health.router)
    application.include_router(auth.router)
    application.include_router(eval_routes.router)
    application.include_router(users.router)
    application.include_router(restaurants.router)
    application.include_router(menu.router)
    application.include_router(cart.router)
    application.include_router(orders.router)
    application.include_router(chat.router)

    # Serve Streamable HTTP MCP directly at /mcp without trailing-slash redirects.
    application.router.routes.append(
        Route("/mcp", endpoint=mcp_app, include_in_schema=False)
    )

    return application


app = create_app()
