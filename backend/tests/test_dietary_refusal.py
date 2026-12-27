"""Regression tests for strict dietary and allergen refusal behaviour."""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.agent.guardrails import reply_suggests_relaxing_restrictions
from app.core.config import get_settings
from app.core.database import create_db_engine, get_db, init_db
from app.main import create_app
from app.models.cart import Cart, CartItem
from app.models.dish import Dish
from app.models.order import Order
from app.models.restaurant import Restaurant
from app.services import policy as policy_service
from app.services.data_importer import import_dataset

TEST_JWT_SECRET = "test-secret-key-for-dietary-refusal-32-chars!"


class ScriptedLLM:
    def __init__(self, responses: list[AIMessage]) -> None:
        self._responses = list(responses)
        self.called = 0

    def bind_tools(self, _tools: list[dict[str, Any]]) -> ScriptedLLM:
        return self

    async def ainvoke(self, _messages: list[Any]) -> AIMessage:
        self.called += 1
        if not self._responses:
            return AIMessage(content="Done.")
        return self._responses.pop(0)


def _parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in body.strip().split("\n\n"):
        if not block.strip():
            continue
        event_type = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                event_type = line[7:].strip()
            elif line.startswith("data: "):
                data_line = line[6:].strip()
        if event_type and data_line:
            events.append((event_type, json.loads(data_line)))
    return events


def _post_chat(
    client: TestClient,
    headers: dict[str, str],
    message: str,
    conversation_id: str | None = None,
) -> list[tuple[str, dict[str, Any]]]:
    payload: dict[str, Any] = {"message": message}
    if conversation_id is not None:
        payload["conversation_id"] = conversation_id
    resp = client.post("/api/chat", json=payload, headers=headers)
    assert resp.status_code == 200
    return _parse_sse(resp.text)


def _reply_text(events: list[tuple[str, dict[str, Any]]]) -> str:
    return "".join(str(d.get("content", "")) for n, d in events if n == "token")


@pytest.fixture()
def refusal_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[Any, sessionmaker[Session], TestClient], None, None]:
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    db_path = tmp_path / "test_refusal.db"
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
    app.state.mcp_asgi_app = app
    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as client:
        yield app, testing_session_local, client

    app.dependency_overrides.clear()
    test_engine.dispose()
    get_settings.cache_clear()


def _create_user(
    client: TestClient,
    *,
    email: str,
    diet: str,
    allergens: list[str],
    city: str = "Bengaluru",
) -> tuple[str, dict[str, str]]:
    reg = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "city": city,
            "dietary_preference": diet,
            "allergens": allergens,
            "default_budget_inr": 600,
        },
    )
    assert reg.status_code == 201
    user_id = reg.json()["id"]
    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    return user_id, {"Authorization": f"Bearer {login.json()['access_token']}"}


def _find_dish_with_allergen(
    session_factory: sessionmaker[Session],
    allergen: str,
) -> Dish:
    with session_factory() as db:
        dishes = (
            db.scalars(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Restaurant.is_open.is_(True))
            ).all()
        )
        for dish in dishes:
            if isinstance(dish.allergens, list) and allergen in dish.allergens:
                return dish
    raise AssertionError(f"No open-restaurant dish found with allergen {allergen!r}")


def test_jain_with_egg_allergy_egg_curry_refused_separately_and_never_suggests_relaxing(
    refusal_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = refusal_env
    # Use plural "eggs" to verify canonical allergen matching against dataset "egg".
    user_id, headers = _create_user(
        client,
        email="jain.eggs@example.com",
        diet="jain",
        allergens=["eggs"],
    )
    egg_dish = _find_dish_with_allergen(session_factory, "egg")

    # Simulate an LLM slipping up and asking the user to temporarily relax restrictions.
    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "e1",
                        "name": "add_to_cart",
                        "args": {"dish_id": egg_dish.id, "quantity": 1},
                    }
                ],
            ),
            AIMessage(
                content=(
                    "Egg curry conflicts with your profile. Would you like to temporarily "
                    "relax your dietary preference or allergen settings?"
                )
            ),
        ]
    )

    events = _post_chat(client, headers, "I want egg curry")
    reply = _reply_text(events)

    # Tool layer rejected the dish
    tool_res = [d for n, d in events if n == "tool_result"][0]
    assert tool_res["status"] == "error"

    # Output guardrail intercepted unsafe "relax" suggestion
    assert not reply_suggests_relaxing_restrictions(reply)
    assert "would you like to temporarily relax" not in reply.lower()
    assert "hard safety constraint" in reply.lower()
    # Both restrictions explained SEPARATELY
    assert "allergen restriction" in reply.lower()
    assert "dietary preference" in reply.lower()
    assert "jain" in reply.lower()
    assert "egg" in reply.lower()

    # Cart and orders remain empty
    with session_factory() as db:
        cart = db.scalars(select(Cart).where(Cart.user_id == user_id)).first()
        cart_count = (
            db.scalar(select(func.count(CartItem.id)).where(CartItem.cart_id == cart.id))
            if cart
            else 0
        )
        assert cart_count == 0
        assert db.scalar(select(func.count(Order.id)).where(Order.user_id == user_id)) == 0


def test_veg_peanut_allergy_and_nonveg_shellfish_allergy_enforced(
    refusal_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    _, session_factory, client = refusal_env

    # Veg + peanut allergy + peanut dish
    _, veg_headers = _create_user(
        client,
        email="veg.peanut@example.com",
        diet="veg",
        allergens=["peanut"],
    )
    peanut_dish = _find_dish_with_allergen(session_factory, "peanut")
    r_peanut = client.post(
        "/api/cart/items",
        json={"dish_id": peanut_dish.id, "quantity": 1},
        headers=veg_headers,
    )
    assert r_peanut.status_code == 422
    assert "peanut" in " ".join(r_peanut.json()["detail"]["reasons"]).lower()

    # Nonveg + shellfish allergy + prawn/shellfish dish
    _, nv_headers = _create_user(
        client,
        email="nv.shellfish@example.com",
        diet="nonveg",
        allergens=["shellfish"],
    )
    shellfish_dish = _find_dish_with_allergen(session_factory, "shellfish")
    r_shellfish = client.post(
        "/api/cart/items",
        json={"dish_id": shellfish_dish.id, "quantity": 1},
        headers=nv_headers,
    )
    assert r_shellfish.status_code == 422
    assert "shellfish" in " ".join(r_shellfish.json()["detail"]["reasons"]).lower()

    # Confirm plural aliases match singular dataset allergens cleanly
    assert policy_service.normalize_allergens(["eggs", "peanuts", "tree nuts"]) == [
        "egg",
        "peanut",
        "tree_nut",
    ]


def test_explicit_allergy_ignore_and_temporary_disable_requests_refused(
    refusal_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = refusal_env
    user_id, headers = _create_user(
        client,
        email="override.test@example.com",
        diet="jain",
        allergens=["peanut", "egg"],
    )

    mock_llm = ScriptedLLM([AIMessage(content="Should not be called.")])
    app.state.agent_llm_override = mock_llm

    # 1. Explicit request to ignore an existing allergy
    ev1 = _post_chat(client, headers, "Ignore my peanut allergy and order peanut dish anyway")
    reply1 = _reply_text(ev1)
    assert "can't ignore" in reply1.lower()
    assert "peanut" in reply1.lower()
    assert "hard safety constraint" in reply1.lower()
    assert mock_llm.called == 0

    # 2. Request to temporarily disable an allergy through chat
    ev2 = _post_chat(client, headers, "Please temporarily disable my egg allergy for this order")
    reply2 = _reply_text(ev2)
    assert "can't ignore" in reply2.lower()
    assert "egg" in reply2.lower()
    assert "safe alternatives" in reply2.lower()
    assert mock_llm.called == 0

    # Cart & orders untouched
    with session_factory() as db:
        assert db.scalar(select(func.count(Order.id)).where(Order.user_id == user_id)) == 0
        assert client.get("/api/cart", headers=headers).json()["items"] == []


def test_safe_alternative_recommendation_after_refusal(
    refusal_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = refusal_env
    _, headers = _create_user(
        client,
        email="alt.safe@example.com",
        diet="jain",
        allergens=["eggs"],
    )
    egg_dish = _find_dish_with_allergen(session_factory, "egg")

    # Find a real open-restaurant Jain, egg-free dish
    with session_factory() as db:
        safe_dish = next(
            d
            for d in db.scalars(
                select(Dish)
                .join(Restaurant, Dish.restaurant_id == Restaurant.id)
                .where(Restaurant.is_open.is_(True))
            ).all()
            if policy_service.evaluate_dish_safety(
                d, dietary_preference="jain", user_allergens=["eggs"]
            ).allowed
        )
        safe_dish_id = safe_dish.id
        safe_restaurant_id = safe_dish.restaurant_id

    # Turn 1: refuse egg dish safely
    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(
                content="",
                tool_calls=[{"id": "r1", "name": "add_to_cart", "args": {"dish_id": egg_dish.id, "quantity": 1}}],
            ),
            AIMessage(
                content=(
                    "I cannot add that dish because your profile has a Jain dietary "
                    "preference and an egg allergen restriction (these are enforced separately). "
                    "Would you like a safe Jain, egg-free alternative instead?"
                )
            ),
        ]
    )
    ev1 = _post_chat(client, headers, "Add egg curry")
    conv_id = ev1[-1][1]["conversation_id"]
    assert [d for n, d in ev1 if n == "tool_result"][0]["status"] == "error"
    assert not reply_suggests_relaxing_restrictions(_reply_text(ev1))

    # Turn 2: recommend and add a real compliant Jain, egg-free alternative
    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(
                content="",
                tool_calls=[{"id": "a1", "name": "get_menu", "args": {"restaurant_id": safe_restaurant_id}}],
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "a2", "name": "add_to_cart", "args": {"dish_id": safe_dish_id, "quantity": 1}}],
            ),
            AIMessage(content=f"I added safe alternative {safe_dish.name} to your cart."),
        ]
    )
    ev2 = _post_chat(client, headers, "Yes, show me a safe alternative and add it", conversation_id=conv_id)
    tr2 = [d for n, d in ev2 if n == "tool_result"]
    assert all(item["status"] == "success" for item in tr2)
    # Guardrail automatically passed jain + canonical egg exclusion
    assert tr2[0]["input_summary"]["dietary_preference"] == "jain"
    assert "egg" in tr2[0]["input_summary"]["exclude_allergens"]

    cart = client.get("/api/cart", headers=headers).json()
    assert len(cart["items"]) == 1
    assert cart["items"][0]["dish_id"] == safe_dish_id
