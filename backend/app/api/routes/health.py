"""Health check endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import check_db_connection, get_db
from app.schemas.restaurant import HealthOut

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut)
def health_check(
    response: Response,
    db: Session = Depends(get_db),
) -> HealthOut:
    """Return application and database health status."""
    settings = get_settings()
    db_healthy = check_db_connection(db)
    if not db_healthy:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return HealthOut(
        status="ok" if db_healthy else "degraded",
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        database="ok" if db_healthy else "unreachable",
    )
