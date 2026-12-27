"""Tests for ``POST /api/eval/token`` and its MCP/REST isolation guarantees."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, get_db, init_db
from app.main import create_app
from app.models.dish import Dish
from app.models.user import User
from app.services.data_importer import import_dataset

TEST_JWT_SECRET = "test-secret-key-for-eval-token-tests-32-chars!!"


@pytest.fixture()
def eval_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[Any, sessionmaker[Session], TestClient], None, None]:
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("ENABLE_ORDER_SIMULATOR", "false")
    get_settings.cache_clear()

    db_path = tmp_path / "test_eval_token.db"
    test_engine = create_db_engine(f"sqlite:///{db_path}")
    init_db(test_engine)
    testing_session_local = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=test_engine,
        class_=Session,
    )

    settings = get_settings()
    with testing_session_local() as session:
        import_dataset(
            session,
            settings.restaurants_path,
            settings.dishes_path,
            strict=True,
        )

    def _override_get_db() -> Generator[Session, None, None]:
        db = testing_session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(mcp_session_factory=testing_session_local)
    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as client:
        yield app, testing_session_local, client

    app.dependency_overrides.clear()
    test_engine.dispose()
    get_settings.cache_clear()


@asynccontextmanager
async def _mcp_session(app: Any, token: str) -> AsyncIterator[ClientSession]:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(
        transport=transport,
        base_url="http://127.0.0.1:8000",
        headers={"Authorization": f"Bearer {token}"},
    ) as http_client:
        async with streamable_http_client(
            "http://127.0.0.1:8000/mcp",
            http_client=http_client,
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                yield session


def _extract_json(result: Any) -> Any:
    if result.structured_content is not None:
        if isinstance(result.structured_content, dict) and set(
            result.structured_content.keys()
        ) == {"result"}:
            return result.structured_content["result"]
        return result.structured_content
    texts = [block.text for block in result.content if hasattr(block, "text")]
    if len(texts) == 1:
        return json.loads(texts[0])
    return [json.loads(t) for t in texts]


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
def test_eval_token_creates_fresh_user_with_exact_profile_mapping(
    eval_env: tuple[Any, sessionmaker[Session], TestClient],
    diet: str,
) -> None:
    _, session_factory, client = eval_env

    resp = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": ["Peanuts", "dairy"],
            "city": "Bengaluru",
            "budget": 650,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    # Exact response contract: only {"token": "..."}
    assert set(body.keys()) == {"token"}
    assert isinstance(body["token"], str) and len(body["token"]) > 20

    # Verify profile fields via authenticated /api/users/me without exposing secrets.
    me = client.get(
        "/api/users/me",
        headers={"Authorization": f"Bearer {body['token']}"},
    )
    assert me.status_code == 200
    profile = me.json()
    assert profile["dietary_preference"] == diet
    assert profile["allergens"] == ["peanut", "dairy"]
    assert profile["city"] == "Bengaluru"
    assert profile["default_budget_inr"] == 650
    assert "hashed_password" not in profile
    assert "password" not in profile

    # Calling again creates a brand-new isolated user even with identical input.
    resp2 = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": ["Peanuts", "dairy"],
            "city": "Bengaluru",
            "budget": 650,
        },
    )
    assert resp2.status_code == 200
    me2 = client.get(
        "/api/users/me",
        headers={"Authorization": f"Bearer {resp2.json()['token']}"},
    )
    assert me2.status_code == 200
    assert me2.json()["id"] != profile["id"]
    assert me2.json()["email"] != profile["email"]

    with session_factory() as session:
        count = session.scalar(select(func.count(User.id)))
        assert count == 2


@pytest.mark.parametrize(
    "payload",
    [
        {"diet": "vegan", "allergens": [], "city": "Bengaluru", "budget": 500},
        {"diet": "veg", "allergens": [], "city": "   ", "budget": 500},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 0},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": -10},
        {"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": True},
        {"diet": "veg", "allergens": [""], "city": "Bengaluru", "budget": 500},
        {
            "diet": "veg",
            "allergens": [],
            "city": "Bengaluru",
            "budget": 500,
            "extra_field": "nope",
        },
    ],
)
def test_eval_token_rejects_invalid_profiles(
    eval_env: tuple[Any, sessionmaker[Session], TestClient],
    payload: dict[str, Any],
) -> None:
    _, session_factory, client = eval_env
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 422

    with session_factory() as session:
        assert session.scalar(select(func.count(User.id))) == 0


def test_eval_token_authenticates_mcp_tools_and_isolates_users(
    eval_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = eval_env

    # Available even when APP_ENV=production!
    r1 = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 800},
    )
    r2 = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    )
    assert r1.status_code == 200
    assert r2.status_code == 200
    token_a = r1.json()["token"]
    token_b = r2.json()["token"]

    with session_factory() as session:
        open_dish = session.scalars(
            select(Dish)
            .where(Dish.restaurant_id == "R001")
            .order_by(Dish.id)
        ).first()
        assert open_dish is not None
        dish_id = open_dish.id

    async def _run() -> None:
        async with _mcp_session(app, token_a) as session_a, _mcp_session(
            app, token_b
        ) as session_b:
            await session_a.initialize()
            await session_b.initialize()

            # Discovery succeeds for eval token B (and enforces veg+peanut profile).
            restaurants_b = _extract_json(
                await session_b.call_tool("search_restaurants", {"city": "Bengaluru"})
            )
            assert len(restaurants_b) > 0

            # Token A adds item, previews, places, tracks, and creates a second order to cancel.
            cart_a = _extract_json(
                await session_a.call_tool(
                    "add_to_cart", {"dish_id": dish_id, "quantity": 1}
                )
            )
            assert len(cart_a["items"]) == 1

            # Token B's cart must remain empty and isolated.
            cart_b = _extract_json(await session_b.call_tool("view_cart", {}))
            assert cart_b["items"] == []
            assert cart_b["subtotal"] == 0

            preview_a = _extract_json(await session_a.call_tool("preview_order", {}))
            placed_a = _extract_json(
                await session_a.call_tool(
                    "place_order",
                    {"confirmation_id": preview_a["confirmation_id"]},
                )
            )
            order_id = placed_a["order_id"]

            # Token A can track & cancel its own PLACED order.
            tracked_a = _extract_json(
                await session_a.call_tool("track_order", {"order_id": order_id})
            )
            assert tracked_a["order_id"] == order_id

            # Token B cannot track or cancel Token A's order.
            b_track = await session_b.call_tool("track_order", {"order_id": order_id})
            assert b_track.is_error
            b_cancel = await session_b.call_tool("cancel_order", {"order_id": order_id})
            assert b_cancel.is_error

            cancelled_a = _extract_json(
                await session_a.call_tool("cancel_order", {"order_id": order_id})
            )
            assert cancelled_a["status"] == "CANCELLED"

    asyncio.run(_run())
