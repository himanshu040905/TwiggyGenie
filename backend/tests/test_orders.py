"""Tests for order preview, confirmation security, placement, tracking, and simulator."""

from __future__ import annotations

import threading
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, get_db, init_db
from app.main import create_app
from app.models.dish import Dish
from app.models.order import Order, OrderConfirmation
from app.models.restaurant import Restaurant
from app.models.user import User
from app.services import order_simulator
from app.services import orders as order_service
from app.services.data_importer import import_dataset

TEST_JWT_SECRET = "test-secret-key-for-order-tests-at-least-32-chars"


@pytest.fixture()
def order_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[sessionmaker[Session], TestClient], None, None]:
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("ENABLE_ORDER_SIMULATOR", "true")
    monkeypatch.setenv("DELIVERY_FEE_INR", "40")
    monkeypatch.setenv("FREE_DELIVERY_MIN_INR", "500")
    monkeypatch.setenv("HIGH_VALUE_ORDER_THRESHOLD_INR", "2000")
    monkeypatch.setenv("ORDER_CONFIRMATION_TTL_MINUTES", "5")
    get_settings.cache_clear()

    db_path = tmp_path / "test_orders.db"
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

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as client:
        yield testing_session_local, client

    app.dependency_overrides.clear()
    test_engine.dispose()
    get_settings.cache_clear()


def _create_user_headers(
    client: TestClient,
    *,
    email: str,
    dietary_preference: str = "nonveg",
    allergens: list[str] | None = None,
    delivery_address: str | None = "42 Indiranagar, Bengaluru",
) -> tuple[str, dict[str, str]]:
    reg = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "city": "Bengaluru",
            "delivery_address": delivery_address,
            "dietary_preference": dietary_preference,
            "allergens": [] if allergens is None else allergens,
            "default_budget_inr": 1000,
        },
    )
    assert reg.status_code == 201
    user_id = reg.json()["id"]

    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    token = login.json()["access_token"]
    return user_id, {"Authorization": f"Bearer {token}"}


def _add_to_cart(client: TestClient, headers: dict[str, str], dish_id: str, qty: int = 1) -> None:
    resp = client.post(
        "/api/cart/items",
        json={"dish_id": dish_id, "quantity": qty},
        headers=headers,
    )
    assert resp.status_code == 200


def test_preview_empty_cart_and_successful_preview_and_place(
    order_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, client = order_env
    _, headers = _create_user_headers(client, email="buyer@example.com")

    # Empty cart rejected
    empty = client.post("/api/orders/preview", headers=headers)
    assert empty.status_code == 400
    assert empty.json()["detail"]["code"] == "EMPTY_CART"

    # Fetch real D0001 price (343 -> below 500 -> delivery fee 40)
    with session_factory() as session:
        d1 = session.get(Dish, "D0001")
        assert d1 is not None
        d1_name, d1_price = d1.name, d1.price

    _add_to_cart(client, headers, "D0001", 1)

    preview_resp = client.post(
        "/api/orders/preview",
        json={"user_lat": 13.04221, "user_lng": 77.61355},
        headers=headers,
    )
    assert preview_resp.status_code == 200
    preview = preview_resp.json()
    assert preview["restaurant_id"] == "R001"
    assert preview["subtotal"] == d1_price
    assert preview["delivery_fee"] == 40
    assert preview["total_amount"] == d1_price + 40
    assert preview["eta_source"] == "coordinates"
    assert preview["delivery_address_snapshot"] == "42 Indiranagar, Bengaluru"
    assert preview["requires_additional_confirmation"] is False
    assert len(preview["confirmation_id"]) >= 32

    # Preview must NOT create order or clear cart
    assert len(client.get("/api/orders", headers=headers).json()) == 0
    assert len(client.get("/api/cart", headers=headers).json()["items"]) == 1

    # Client cannot submit tampered totals
    tampered = client.post(
        "/api/orders/place",
        json={"confirmation_id": preview["confirmation_id"], "total_amount": 1},
        headers=headers,
    )
    assert tampered.status_code == 422

    # Successful placement
    placed_resp = client.post(
        "/api/orders/place",
        json={"confirmation_id": preview["confirmation_id"]},
        headers=headers,
    )
    assert placed_resp.status_code == 201
    order = placed_resp.json()
    assert order["status"] == "PLACED"
    assert order["subtotal"] == d1_price
    assert order["delivery_fee"] == 40
    assert order["total_amount"] == d1_price + 40
    assert order["items"][0]["dish_name_snapshot"] == d1_name
    assert order["items"][0]["unit_price_snapshot"] == d1_price
    assert order["items"][0]["line_total"] == d1_price
    assert len(order["events"]) == 1
    assert order["events"][0]["previous_status"] is None
    assert order["events"][0]["new_status"] == "PLACED"

    # Cart cleared after successful placement
    cart_after = client.get("/api/cart", headers=headers).json()
    assert cart_after["items"] == []
    assert cart_after["restaurant_id"] is None


def test_confirmation_security_invalid_expired_reused_and_cross_user(
    order_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, client = order_env
    _, alice_headers = _create_user_headers(client, email="alice.ord@example.com")
    _, bob_headers = _create_user_headers(client, email="bob.ord@example.com")

    # Invalid confirmation ID
    invalid = client.post(
        "/api/orders/place",
        json={"confirmation_id": "nonexistent-confirmation-id-123456"},
        headers=alice_headers,
    )
    assert invalid.status_code == 404

    _add_to_cart(client, alice_headers, "D0001", 1)
    cid = client.post("/api/orders/preview", headers=alice_headers).json()["confirmation_id"]

    # Another user cannot use Alice's confirmation ID
    cross = client.post(
        "/api/orders/place",
        json={"confirmation_id": cid},
        headers=bob_headers,
    )
    assert cross.status_code == 403
    assert cross.json()["detail"]["code"] == "CONFIRMATION_FORBIDDEN"

    # Expired confirmation rejected and cart preserved
    with session_factory() as session:
        conf = session.get(OrderConfirmation, cid)
        assert conf is not None
        conf.expires_at = datetime.now(UTC) - timedelta(seconds=10)
        session.commit()

    expired = client.post(
        "/api/orders/place",
        json={"confirmation_id": cid},
        headers=alice_headers,
    )
    assert expired.status_code == 409
    assert expired.json()["detail"]["code"] == "CONFIRMATION_EXPIRED"
    assert len(client.get("/api/cart", headers=alice_headers).json()["items"]) == 1

    # Fresh confirmation succeeds once, then reuse is rejected
    cid2 = client.post("/api/orders/preview", headers=alice_headers).json()["confirmation_id"]
    ok = client.post("/api/orders/place", json={"confirmation_id": cid2}, headers=alice_headers)
    assert ok.status_code == 201

    reused = client.post("/api/orders/place", json={"confirmation_id": cid2}, headers=alice_headers)
    assert reused.status_code == 409
    assert reused.json()["detail"]["code"] == "CONFIRMATION_ALREADY_USED"


def test_place_rejects_cart_price_restaurant_and_policy_drift_after_preview(
    order_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, client = order_env
    _, headers = _create_user_headers(
        client,
        email="drift@example.com",
        dietary_preference="veg",
    )

    # 1. Cart changed after preview
    _add_to_cart(client, headers, "D0001", 1)
    cid_cart = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    _add_to_cart(client, headers, "D0001", 1)  # qty now 2
    drift_cart = client.post("/api/orders/place", json={"confirmation_id": cid_cart}, headers=headers)
    assert drift_cart.status_code == 409
    assert drift_cart.json()["detail"]["code"] == "CART_CHANGED"

    # 2. Price changed after preview
    cid_price = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    with session_factory() as session:
        d1 = session.get(Dish, "D0001")
        assert d1 is not None
        original_price = d1.price
        d1.price = original_price + 50
        session.commit()

    drift_price = client.post("/api/orders/place", json={"confirmation_id": cid_price}, headers=headers)
    assert drift_price.status_code == 409
    assert drift_price.json()["detail"]["code"] == "PRICE_CHANGED"
    assert len(client.get("/api/cart", headers=headers).json()["items"]) == 1

    # Restore price
    with session_factory() as session:
        d1 = session.get(Dish, "D0001")
        assert d1 is not None
        d1.price = original_price
        session.commit()

    # 3. Restaurant closed after preview
    cid_closed = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    with session_factory() as session:
        r1 = session.get(Restaurant, "R001")
        assert r1 is not None
        r1.is_open = False
        session.commit()

    drift_closed = client.post("/api/orders/place", json={"confirmation_id": cid_closed}, headers=headers)
    assert drift_closed.status_code == 409
    assert drift_closed.json()["detail"]["code"] == "RESTAURANT_CLOSED"

    # Reopen restaurant
    with session_factory() as session:
        r1 = session.get(Restaurant, "R001")
        assert r1 is not None
        r1.is_open = True
        session.commit()

    # 4. Dietary policy violation after preview (user updates profile to jain)
    cid_policy = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    client.put("/api/users/me", json={"dietary_preference": "jain"}, headers=headers)
    drift_policy = client.post("/api/orders/place", json={"confirmation_id": cid_policy}, headers=headers)
    assert drift_policy.status_code == 422
    assert drift_policy.json()["detail"]["code"] == "SAFETY_POLICY_VIOLATION"
    assert len(client.get("/api/cart", headers=headers).json()["items"]) == 1


def test_high_value_order_requires_additional_confirmation(
    order_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = order_env
    _, headers = _create_user_headers(client, email="bigorder@example.com")

    # D0001 = 343 * 7 = 2401 -> free delivery (>= 500), total 2401 > 2000
    _add_to_cart(client, headers, "D0001", 7)
    preview = client.post("/api/orders/preview", headers=headers).json()
    assert preview["delivery_fee"] == 0
    assert preview["total_amount"] > 2000
    assert preview["requires_additional_confirmation"] is True
    assert preview["additional_confirmation_reason"]

    cid = preview["confirmation_id"]
    blocked = client.post("/api/orders/place", json={"confirmation_id": cid}, headers=headers)
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "ADDITIONAL_CONFIRMATION_REQUIRED"
    assert len(client.get("/api/cart", headers=headers).json()["items"]) == 1

    # With explicit additional confirmation -> succeeds and clears cart
    placed = client.post(
        "/api/orders/place",
        json={"confirmation_id": cid, "additional_confirmation": True},
        headers=headers,
    )
    assert placed.status_code == 201
    assert placed.json()["total_amount"] == preview["total_amount"]
    assert client.get("/api/cart", headers=headers).json()["items"] == []


def test_order_isolation_lifecycle_transitions_and_cancellation(
    order_env: tuple[sessionmaker[Session], TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory, client = order_env
    _, alice_headers = _create_user_headers(client, email="alice.life@example.com")
    _, bob_headers = _create_user_headers(client, email="bob.life@example.com")

    # Place order 1 for Alice and advance full lifecycle
    _add_to_cart(client, alice_headers, "D0001", 1)
    cid1 = client.post("/api/orders/preview", headers=alice_headers).json()["confirmation_id"]
    order1_id = client.post(
        "/api/orders/place",
        json={"confirmation_id": cid1},
        headers=alice_headers,
    ).json()["id"]

    # Bob cannot read, cancel, or advance Alice's order
    assert client.get("/api/orders", headers=bob_headers).json() == []
    assert client.get(f"/api/orders/{order1_id}", headers=bob_headers).status_code == 404
    assert client.post(f"/api/orders/{order1_id}/cancel", headers=bob_headers).status_code == 404
    assert client.post(f"/api/orders/{order1_id}/advance", headers=bob_headers).status_code == 404

    # Advance deterministically: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    expected_sequence = ["ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
    for expected in expected_sequence:
        resp = client.post(f"/api/orders/{order1_id}/advance", headers=alice_headers)
        assert resp.status_code == 200
        assert resp.json()["status"] == expected

        # Cannot cancel once PREPARING or later
        if expected in {"PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"}:
            cancel_blocked = client.post(
                f"/api/orders/{order1_id}/cancel",
                headers=alice_headers,
            )
            assert cancel_blocked.status_code == 409

    # Advancing terminal DELIVERED order rejected
    assert client.post(f"/api/orders/{order1_id}/advance", headers=alice_headers).status_code == 409

    # Backward transition rejected by simulator
    with session_factory() as session:
        order1 = session.get(Order, order1_id)
        assert order1 is not None
        with pytest.raises(order_simulator.InvalidOrderTransitionError):
            order_simulator.transition_order_status(session, order1, "PREPARING")

    detail = client.get(f"/api/orders/{order1_id}", headers=alice_headers).json()
    assert [e["new_status"] for e in detail["events"]] == [
        "PLACED",
        "ACCEPTED",
        "PREPARING",
        "OUT_FOR_DELIVERY",
        "DELIVERED",
    ]

    # Early cancellation works and records event
    _add_to_cart(client, alice_headers, "D0005", 1)
    cid2 = client.post("/api/orders/preview", headers=alice_headers).json()["confirmation_id"]
    order2_id = client.post(
        "/api/orders/place",
        json={"confirmation_id": cid2},
        headers=alice_headers,
    ).json()["id"]
    cancelled = client.post(
        f"/api/orders/{order2_id}/cancel",
        json={"reason": "Changed my mind"},
        headers=alice_headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["events"][-1]["new_status"] == "CANCELLED"
    assert cancelled.json()["events"][-1]["description"] == "Changed my mind"

    # Re-cancelling or advancing cancelled order rejected
    assert client.post(f"/api/orders/{order2_id}/cancel", headers=alice_headers).status_code == 409
    assert client.post(f"/api/orders/{order2_id}/advance", headers=alice_headers).status_code == 409

    # Simulator cannot accept an order if restaurant is closed
    _add_to_cart(client, alice_headers, "D0005", 1)
    cid3 = client.post("/api/orders/preview", headers=alice_headers).json()["confirmation_id"]
    order3_id = client.post(
        "/api/orders/place",
        json={"confirmation_id": cid3},
        headers=alice_headers,
    ).json()["id"]
    with session_factory() as session:
        r1 = session.get(Restaurant, "R001")
        assert r1 is not None
        r1.is_open = False
        session.commit()
    assert client.post(f"/api/orders/{order3_id}/advance", headers=alice_headers).status_code == 409

    # Simulator endpoint disabled in production
    monkeypatch.setenv("APP_ENV", "production")
    get_settings.cache_clear()
    assert client.post(f"/api/orders/{order3_id}/advance", headers=alice_headers).status_code == 404
    get_settings.cache_clear()


def test_concurrent_replayed_order_placement_allows_only_one_winner(
    order_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, client = order_env
    user_id, headers = _create_user_headers(client, email="race@example.com")

    _add_to_cart(client, headers, "D0001", 1)
    cid = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]

    barrier = threading.Barrier(2)
    results: list[str] = []
    lock = threading.Lock()

    def _attempt_place() -> None:
        with session_factory() as session:
            user = session.get(User, user_id)
            assert user is not None
            barrier.wait()
            try:
                order_service.place_order(session, user, confirmation_id=cid)
                outcome = "placed"
            except (
                order_service.ConfirmationAlreadyUsedError,
                order_service.EmptyCartError,
            ):
                outcome = "rejected"
            with lock:
                results.append(outcome)

    t1 = threading.Thread(target=_attempt_place)
    t2 = threading.Thread(target=_attempt_place)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert sorted(results) == ["placed", "rejected"]
    with session_factory() as session:
        order_count = session.scalar(
            select(func.count(Order.id)).where(Order.user_id == user_id)
        )
        assert order_count == 1
