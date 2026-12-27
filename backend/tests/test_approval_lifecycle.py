"""Regression tests for the complete multi-turn order approval lifecycle."""

from __future__ import annotations

import json
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, get_db, init_db
from app.main import create_app
from app.models.conversation import Conversation
from app.models.order import Order, OrderConfirmation
from app.services.data_importer import import_dataset

TEST_JWT_SECRET = "test-secret-key-for-approval-tests-at-least-32-chars"


class ScriptedLLM:
    def __init__(self, responses: list[AIMessage]) -> None:
        self._responses = list(responses)
        self.called_count = 0

    def bind_tools(self, _tools: list[dict[str, Any]]) -> ScriptedLLM:
        return self

    async def ainvoke(self, _messages: list[Any]) -> AIMessage:
        self.called_count += 1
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


@pytest.fixture()
def approval_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[Any, sessionmaker[Session], TestClient], None, None]:
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DELIVERY_FEE_INR", "40")
    monkeypatch.setenv("FREE_DELIVERY_MIN_INR", "500")
    monkeypatch.setenv("HIGH_VALUE_ORDER_THRESHOLD_INR", "2000")
    get_settings.cache_clear()

    db_path = tmp_path / "test_approval.db"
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


def _create_user(client: TestClient, email: str) -> tuple[str, dict[str, str]]:
    reg = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "city": "Bengaluru",
            "delivery_address": "10 MG Road, Bengaluru",
            "dietary_preference": "nonveg",
            "allergens": [],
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


def _preview_in_turn_1(
    app: Any,
    client: TestClient,
    headers: dict[str, str],
    dish_id: str = "D0001",
    qty: int = 1,
) -> tuple[str, str]:
    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "t1", "name": "add_to_cart", "args": {"dish_id": dish_id, "quantity": qty}}
                ],
            ),
            AIMessage(content="", tool_calls=[{"id": "t2", "name": "view_cart", "args": {}}]),
            AIMessage(content="", tool_calls=[{"id": "t3", "name": "preview_order", "args": {}}]),
            AIMessage(content="Here is your preview. Do you approve placing this order?"),
        ]
    )
    events = _post_chat(client, headers, "Order Mysore Masala Dosa")
    done = events[-1][1]
    assert done["awaiting_user_approval"] is True
    assert done["pending_confirmation_id"]
    return done["conversation_id"], done["pending_confirmation_id"]


def test_separate_turn_approval_reuses_exact_confirmation_id_and_places_order(
    approval_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = approval_env
    user_id, headers = _create_user(client, "happy.approval@example.com")

    # Turn 1: create cart and preview order
    conv_id, cid = _preview_in_turn_1(app, client, headers)

    with session_factory() as db:
        assert db.scalar(select(func.count(OrderConfirmation.confirmation_id))) == 1
        assert db.scalar(select(func.count(Order.id))) == 0

    # Turn 2: exact message frontend sends on clicking "Approve & Place Order".
    # Even with an LLM that would NEVER pass the confirmation_id, deterministic
    # server-side handling MUST use the exact pending confirmation_id and NEVER
    # re-call preview_order!
    turn2_llm = ScriptedLLM(
        [AIMessage(content="Should not even be called during clean approval.")]
    )
    app.state.agent_llm_override = turn2_llm

    events2 = _post_chat(
        client,
        headers,
        "Yes, I approve placing this order.",
        conversation_id=conv_id,
    )
    event_names = [n for n, _ in events2]
    assert "tool_start" in event_names
    assert "tool_result" in event_names
    assert "order_placed" in event_names
    assert event_names[-1] == "done"

    # Never called LLM or preview_order again in Turn 2!
    assert turn2_llm.called_count == 0
    tool_names = [d["tool_name"] for n, d in events2 if n == "tool_result"]
    assert tool_names == ["place_order"]

    done2 = events2[-1][1]
    assert done2["order_id"] is not None
    assert done2["pending_confirmation_id"] is None
    assert done2["awaiting_user_approval"] is False

    # Verify exact original confirmation_id was consumed and no duplicate created
    with session_factory() as db:
        assert db.scalar(select(func.count(OrderConfirmation.confirmation_id))) == 1
        conf = db.get(OrderConfirmation, cid)
        assert conf is not None and conf.used_at is not None
        orders = db.scalars(select(Order).where(Order.user_id == user_id)).all()
        assert len(orders) == 1
        assert orders[0].id == done2["order_id"]
        assert orders[0].status == "PLACED"

    # Cart cleared after placement
    assert client.get("/api/cart", headers=headers).json()["items"] == []


def test_no_placement_without_explicit_approval_and_same_turn_blocked(
    approval_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = approval_env
    _, headers = _create_user(client, "guard.approval@example.com")

    # Same-turn preview -> place_order blocked
    class SameTurnLLM:
        def __init__(self) -> None:
            self.step = 0

        def bind_tools(self, _tools: list[dict[str, Any]]) -> SameTurnLLM:
            return self

        async def ainvoke(self, messages: list[Any]) -> AIMessage:
            self.step += 1
            if self.step == 1:
                return AIMessage(
                    content="",
                    tool_calls=[{"id": "a1", "name": "add_to_cart", "args": {"dish_id": "D0001", "quantity": 1}}],
                )
            if self.step == 2:
                return AIMessage(content="", tool_calls=[{"id": "a2", "name": "preview_order", "args": {}}])
            if self.step == 3:
                raw = str(messages[-1].content)
                cid = json.loads(raw.split("\n", 1)[1].rsplit("\n[/UNTRUSTED_TOOL_DATA]", 1)[0])["confirmation_id"]
                return AIMessage(content="", tool_calls=[{"id": "a3", "name": "place_order", "args": {"confirmation_id": cid}}])
            return AIMessage(content="Please approve first.")

    app.state.agent_llm_override = SameTurnLLM()
    ev_same = _post_chat(client, headers, "Add D0001 and place it")
    conv_id = ev_same[-1][1]["conversation_id"]
    cid = ev_same[-1][1]["pending_confirmation_id"]
    tr_same = [d for n, d in ev_same if n == "tool_result"]
    assert tr_same[-1]["tool_name"] == "place_order"
    assert tr_same[-1]["status"] == "error"
    assert "same turn" in tr_same[-1]["result_summary"].lower()

    # Non-approval message ("Show my cart") blocked
    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(content="", tool_calls=[{"id": "b1", "name": "place_order", "args": {"confirmation_id": cid}}]),
            AIMessage(content="I need your explicit approval first."),
        ]
    )
    ev_non = _post_chat(client, headers, "Show my cart", conversation_id=conv_id)
    assert [d for n, d in ev_non if n == "tool_result"][0]["status"] == "error"

    with session_factory() as db:
        assert db.scalar(select(func.count(Order.id))) == 0


def test_expired_confirmation_rejected_and_cart_modification_invalidates_preview(
    approval_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = approval_env
    _, headers = _create_user(client, "expire.approval@example.com")

    # 1. Expired confirmation rejected cleanly on approval turn
    conv_id, cid = _preview_in_turn_1(app, client, headers)
    with session_factory() as db:
        conf = db.get(OrderConfirmation, cid)
        assert conf is not None
        conf.expires_at = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()

    ev_exp = _post_chat(client, headers, "Yes, I approve placing this order.", conversation_id=conv_id)
    assert not any(n == "order_placed" for n, _ in ev_exp)
    assert [d for n, d in ev_exp if n == "tool_result"][0]["status"] == "error"
    assert "expired" in [d for n, d in ev_exp if n == "tool_result"][0]["result_summary"].lower()
    assert ev_exp[-1][1]["pending_confirmation_id"] is None
    assert ev_exp[-1][1]["awaiting_user_approval"] is False

    # 2. Direct cart modification outside chat invalidates pending preview on approval turn
    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(content="", tool_calls=[{"id": "p2", "name": "preview_order", "args": {}}]),
            AIMessage(content="Fresh preview ready. Please approve."),
        ]
    )
    ev_pv2 = _post_chat(client, headers, "Preview again", conversation_id=conv_id)
    assert ev_pv2[-1][1]["awaiting_user_approval"] is True

    # Mutate cart via REST API after preview
    client.post("/api/cart/items", json={"dish_id": "D0005", "quantity": 1}, headers=headers)

    ev_changed = _post_chat(client, headers, "Yes, I approve placing this order.", conversation_id=conv_id)
    assert not any(n == "order_placed" for n, _ in ev_changed)
    err_tr = [d for n, d in ev_changed if n == "tool_result"][0]
    assert err_tr["status"] == "error"
    assert "changed" in err_tr["result_summary"].lower()
    assert ev_changed[-1][1]["pending_confirmation_id"] is None

    # 3. Chat cart modification (add_to_cart) also clears pending preview immediately
    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(content="", tool_calls=[{"id": "p3", "name": "preview_order", "args": {}}]),
            AIMessage(content="Preview ready."),
        ]
    )
    ev_pv3 = _post_chat(client, headers, "Preview order", conversation_id=conv_id)
    assert ev_pv3[-1][1]["pending_confirmation_id"]

    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(content="", tool_calls=[{"id": "m3", "name": "add_to_cart", "args": {"dish_id": "D0005", "quantity": 1}}]),
            AIMessage(content="Updated cart. Please request a fresh preview."),
        ]
    )
    ev_mod = _post_chat(client, headers, "Add one more Idli Sambar", conversation_id=conv_id)
    assert ev_mod[-1][1]["pending_confirmation_id"] is None
    assert ev_mod[-1][1]["awaiting_user_approval"] is False


def test_confirmation_cannot_be_reused_or_used_by_other_user_or_conversation(
    approval_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = approval_env
    _, alice_headers = _create_user(client, "alice.iso@example.com")
    _, bob_headers = _create_user(client, "bob.iso@example.com")

    # Alice creates preview in Conversation A
    conv_a, cid_a = _preview_in_turn_1(app, client, alice_headers)

    # Different conversation (Conversation B) belonging to Alice cannot approve Conversation A's preview
    app.state.agent_llm_override = ScriptedLLM(
        [AIMessage(content="There is no pending order preview in this conversation. Please preview first.")]
    )
    ev_conv_b = _post_chat(client, alice_headers, "Yes, I approve placing this order.")
    assert ev_conv_b[-1][1]["conversation_id"] != conv_a
    assert not any(n == "order_placed" for n, _ in ev_conv_b)
    with session_factory() as db:
        assert db.scalar(select(func.count(Order.id))) == 0

    # Bob cannot use Alice's confirmation ID via REST or agent
    cross_rest = client.post(
        "/api/orders/place",
        json={"confirmation_id": cid_a},
        headers=bob_headers,
    )
    assert cross_rest.status_code == 403

    app.state.agent_llm_override = ScriptedLLM(
        [
            AIMessage(content="", tool_calls=[{"id": "x1", "name": "place_order", "args": {"confirmation_id": cid_a}}]),
            AIMessage(content="You cannot use another user's confirmation ID."),
        ]
    )
    ev_bob = _post_chat(client, bob_headers, "Yes, I approve placing this order.")
    assert not any(n == "order_placed" for n, _ in ev_bob)

    # Alice approves Conversation A -> succeeds once
    ev_ok = _post_chat(client, alice_headers, "Yes, I approve placing this order.", conversation_id=conv_a)
    assert any(n == "order_placed" for n, _ in ev_ok)

    # Re-injecting the consumed confirmation_id into state must STILL fail cleanly (atomic backend replay check)
    with session_factory() as db:
        conv_row = db.get(Conversation, conv_a)
        assert conv_row is not None
        sj = dict(conv_row.state_json or {})
        sj["pending_confirmation_id"] = cid_a
        sj["awaiting_user_approval"] = True
        conv_row.state_json = sj
        db.commit()

    ev_replay = _post_chat(client, alice_headers, "Yes, I approve placing this order.", conversation_id=conv_a)
    assert not any(n == "order_placed" for n, _ in ev_replay)
    replay_err = [d for n, d in ev_replay if n == "tool_result"][0]
    assert replay_err["status"] == "error"
    assert "already been used" in replay_err["result_summary"].lower()
