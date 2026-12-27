"""Application configuration loaded from environment variables."""

from __future__ import annotations

import logging
import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Paths relative to backend/app/core/config.py
BACKEND_DIR = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_DIR.parent

# Load backend/.env first if present, without overriding explicit env vars
load_dotenv(BACKEND_DIR / ".env", override=False)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int, *, min_value: int = 1) -> int:
    if value is None or not value.strip():
        return default
    parsed = int(value.strip())
    if parsed < min_value:
        raise ValueError(f"Expected integer >= {min_value}, got {parsed}.")
    return parsed


def _parse_csv(value: str | None) -> list[str]:
    if not value:
        return []
    return [item.strip() for item in value.split(",") if item.strip()]


def _extract_origin(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return "http://127.0.0.1:8000"


def _extract_host_patterns(url: str) -> list[str]:
    parsed = urlparse(url)
    hostname = parsed.hostname
    if not hostname:
        return []
    formatted = f"[{hostname}]" if ":" in hostname and not hostname.startswith("[") else hostname
    patterns = [formatted, f"{formatted}:*"]
    if parsed.netloc and parsed.netloc not in patterns:
        patterns.append(parsed.netloc)
    return patterns


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def _resolve_mcp_allowed_hosts(
    raw_hosts: str | None,
    resource_server_url: str,
) -> list[str]:
    explicit = _parse_csv(raw_hosts)
    if explicit:
        return _dedupe_preserve_order(explicit)
    defaults = [
        "127.0.0.1:*",
        "localhost:*",
        "[::1]:*",
        "testserver",
    ]
    defaults.extend(_extract_host_patterns(resource_server_url))
    return _dedupe_preserve_order(defaults)


def _resolve_mcp_allowed_origins(
    raw_origins: str | None,
    cors_origins: list[str],
    resource_server_url: str,
) -> list[str]:
    explicit = _parse_csv(raw_origins)
    if explicit:
        return _dedupe_preserve_order(explicit)
    defaults = [
        "http://127.0.0.1:*",
        "http://localhost:*",
        "http://[::1]:*",
        "http://testserver",
        _extract_origin(resource_server_url),
        *cors_origins,
    ]
    return _dedupe_preserve_order(defaults)


def _parse_cors_origins(value: str | None) -> list[str]:
    if not value:
        return [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5173",
        ]
    return [origin.strip() for origin in value.split(",") if origin.strip()]


def _resolve_default_data_dir() -> Path:
    """Resolve dataset directory without moving original files.

    If DATA_DIR is explicitly set in the environment, use it verbatim.
    Otherwise prefer `<project_root>/data/raw` when it contains
    `restaurants.json`, falling back to `<project_root>`.
    """
    explicit = os.getenv("DATA_DIR")
    if explicit:
        path = Path(explicit)
        if not path.is_absolute():
            return (BACKEND_DIR / path).resolve()
        return path.resolve()

    raw_dir = PROJECT_ROOT / "data" / "raw"
    if (raw_dir / "restaurants.json").is_file():
        return raw_dir
    return PROJECT_ROOT


class Settings(BaseModel):
    """Typed application settings sourced from environment variables."""

    app_name: str = Field(default="Twiggy Genie API")
    app_version: str = Field(default="0.1.0")
    app_env: str = Field(default="development")
    debug: bool = Field(default=False)
    log_level: str = Field(default="INFO")
    database_url: str = Field(default=f"sqlite:///{BACKEND_DIR / 'twiggy_genie.db'}")
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            "http://localhost:5173",
        ]
    )
    data_dir: Path = Field(default_factory=_resolve_default_data_dir)
    restaurants_filename: str = Field(default="restaurants.json")
    dishes_filename: str = Field(default="dishes.json")
    jwt_secret_key: str = Field(default="")
    jwt_algorithm: str = Field(default="HS256")
    jwt_access_token_expire_minutes: int = Field(default=60, ge=1)
    delivery_fee_inr: int = Field(default=40, ge=0)
    free_delivery_min_inr: int = Field(default=500, ge=0)
    high_value_order_threshold_inr: int = Field(default=2000, ge=1)
    order_confirmation_ttl_minutes: int = Field(default=5, ge=1)
    enable_order_simulator: bool = Field(default=True)
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")
    mcp_server_url: str = Field(default="http://127.0.0.1:8000/mcp")
    mcp_issuer_url: str = Field(default="http://127.0.0.1:8000")
    mcp_resource_server_url: str = Field(default="http://127.0.0.1:8000/mcp")
    mcp_allowed_hosts: list[str] = Field(
        default_factory=lambda: [
            "127.0.0.1:*",
            "localhost:*",
            "[::1]:*",
            "testserver",
        ]
    )
    mcp_allowed_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:*",
            "http://localhost:*",
            "http://[::1]:*",
            "http://testserver",
        ]
    )
    mcp_enable_dns_rebinding_protection: bool = Field(default=True)

    @property
    def restaurants_path(self) -> Path:
        return self.data_dir / self.restaurants_filename

    @property
    def dishes_path(self) -> Path:
        return self.data_dir / self.dishes_filename


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings built from environment variables."""
    cors_origins = _parse_cors_origins(os.getenv("CORS_ORIGINS"))
    mcp_server_url = os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8000/mcp").strip()
    mcp_resource_server_url = (
        os.getenv("MCP_RESOURCE_SERVER_URL", "").strip() or mcp_server_url
    )
    mcp_issuer_url = (
        os.getenv("MCP_ISSUER_URL", "").strip()
        or _extract_origin(mcp_resource_server_url)
    )
    return Settings(
        app_name=os.getenv("APP_NAME", "Twiggy Genie API"),
        app_version=os.getenv("APP_VERSION", "0.1.0"),
        app_env=os.getenv("APP_ENV", "development"),
        debug=_parse_bool(os.getenv("DEBUG"), default=False),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        database_url=os.getenv(
            "DATABASE_URL",
            f"sqlite:///{BACKEND_DIR / 'twiggy_genie.db'}",
        ),
        cors_origins=cors_origins,
        data_dir=_resolve_default_data_dir(),
        restaurants_filename=os.getenv("RESTAURANTS_FILE", "restaurants.json"),
        dishes_filename=os.getenv("DISHES_FILE", "dishes.json"),
        jwt_secret_key=os.getenv("JWT_SECRET_KEY", "").strip(),
        jwt_algorithm=os.getenv("JWT_ALGORITHM", "HS256").strip().upper(),
        jwt_access_token_expire_minutes=_parse_int(
            os.getenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES"),
            default=60,
            min_value=1,
        ),
        delivery_fee_inr=_parse_int(
            os.getenv("DELIVERY_FEE_INR"),
            default=40,
            min_value=0,
        ),
        free_delivery_min_inr=_parse_int(
            os.getenv("FREE_DELIVERY_MIN_INR"),
            default=500,
            min_value=0,
        ),
        high_value_order_threshold_inr=_parse_int(
            os.getenv("HIGH_VALUE_ORDER_THRESHOLD_INR"),
            default=2000,
            min_value=1,
        ),
        order_confirmation_ttl_minutes=_parse_int(
            os.getenv("ORDER_CONFIRMATION_TTL_MINUTES"),
            default=5,
            min_value=1,
        ),
        enable_order_simulator=_parse_bool(
            os.getenv("ENABLE_ORDER_SIMULATOR"),
            default=os.getenv("APP_ENV", "development").strip().lower() != "production",
        ),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite",
        mcp_server_url=mcp_server_url,
        mcp_issuer_url=mcp_issuer_url,
        mcp_resource_server_url=mcp_resource_server_url,
        mcp_allowed_hosts=_resolve_mcp_allowed_hosts(
            os.getenv("MCP_ALLOWED_HOSTS"),
            mcp_resource_server_url,
        ),
        mcp_allowed_origins=_resolve_mcp_allowed_origins(
            os.getenv("MCP_ALLOWED_ORIGINS"),
            cors_origins,
            mcp_resource_server_url,
        ),
        mcp_enable_dns_rebinding_protection=_parse_bool(
            os.getenv("MCP_ENABLE_DNS_REBINDING_PROTECTION"),
            default=True,
        ),
    )


def configure_logging(level: str | None = None) -> None:
    """Configure structured root logging once for the app and CLI scripts."""
    resolved_level = (level or get_settings().log_level).upper()
    numeric_level = getattr(logging, resolved_level, logging.INFO)
    logging.basicConfig(
        level=numeric_level,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    )
