"""Tests for user registration, JWT login, and protected profile endpoints."""

from __future__ import annotations

from collections.abc import Generator
from datetime import timedelta
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, get_db, init_db
from app.core.security import create_access_token, verify_password
from app.main import create_app
from app.models.user import User

TEST_JWT_SECRET = "test-secret-key-for-unit-tests-at-least-32-chars"


@pytest.fixture()
def auth_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[sessionmaker[Session], TestClient], None, None]:
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("JWT_ACCESS_TOKEN_EXPIRE_MINUTES", "60")
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    db_path = tmp_path / "test_auth.db"
    test_engine = create_db_engine(f"sqlite:///{db_path}")
    init_db(test_engine)
    testing_session_local = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=test_engine,
        class_=Session,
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


def _register_payload(
    *,
    email: str = "alice@example.com",
    password: str = "StrongPass123!",
    full_name: str | None = "Alice Sharma",
    city: str = "Bengaluru",
    delivery_address: str | None = "12 MG Road",
    dietary_preference: str = "veg",
    allergens: list[str] | None = None,
    default_budget_inr: int = 450,
) -> dict[str, object]:
    return {
        "email": email,
        "password": password,
        "full_name": full_name,
        "city": city,
        "delivery_address": delivery_address,
        "dietary_preference": dietary_preference,
        "allergens": ["Peanut", "dairy", "peanut"] if allergens is None else allergens,
        "default_budget_inr": default_budget_inr,
    }


def _login(client: TestClient, email: str, password: str) -> str:
    resp = client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200
    return resp.json()["access_token"]


def test_successful_registration_hashes_password_and_hides_hash(
    auth_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, client = auth_env
    payload = _register_payload(email="Alice@Example.com", dietary_preference="jain")

    resp = client.post("/api/auth/register", json=payload)
    assert resp.status_code == 201
    body = resp.json()

    assert body["email"] == "alice@example.com"
    assert body["full_name"] == "Alice Sharma"
    assert body["city"] == "Bengaluru"
    assert body["delivery_address"] == "12 MG Road"
    assert body["dietary_preference"] == "jain"
    assert body["allergens"] == ["peanut", "dairy"]
    assert body["default_budget_inr"] == 450
    assert "hashed_password" not in body
    assert "password" not in body

    with session_factory() as session:
        user = session.get(User, body["id"])
        assert user is not None
        assert user.hashed_password != "StrongPass123!"
        assert user.hashed_password.startswith("$2")
        assert verify_password("StrongPass123!", user.hashed_password)
        assert not verify_password("WrongPassword!", user.hashed_password)


def test_duplicate_email_rejected_case_insensitively(
    auth_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = auth_env
    assert client.post("/api/auth/register", json=_register_payload()).status_code == 201

    dup = client.post(
        "/api/auth/register",
        json=_register_payload(email="ALICE@example.com"),
    )
    assert dup.status_code == 409
    assert "already registered" in dup.json()["detail"].lower()


def test_successful_login_and_invalid_credentials(
    auth_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = auth_env
    client.post("/api/auth/register", json=_register_payload())

    ok = client.post(
        "/api/auth/login",
        json={"email": "ALICE@example.com", "password": "StrongPass123!"},
    )
    assert ok.status_code == 200
    token_data = ok.json()
    assert token_data["token_type"] == "bearer"
    assert token_data["expires_in"] == 3600
    assert token_data["access_token"]
    assert "hashed_password" not in token_data["user"]
    assert token_data["user"]["email"] == "alice@example.com"

    wrong_pw = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "IncorrectPassword!"},
    )
    assert wrong_pw.status_code == 401
    assert wrong_pw.headers.get("www-authenticate") == "Bearer"

    unknown_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "StrongPass123!"},
    )
    assert unknown_email.status_code == 401
    assert wrong_pw.json()["detail"] == unknown_email.json()["detail"]


def test_protected_endpoints_reject_missing_invalid_and_expired_tokens(
    auth_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = auth_env
    reg = client.post("/api/auth/register", json=_register_payload())
    user_id = reg.json()["id"]

    # No token
    assert client.get("/api/users/me").status_code == 401
    assert client.put("/api/users/me", json={"city": "Pune"}).status_code == 401

    # Malformed token
    bad_headers = {"Authorization": "Bearer not-a-valid-jwt"}
    assert client.get("/api/users/me", headers=bad_headers).status_code == 401

    # Signed with a different secret
    forged_token = jwt.encode(
        {"sub": user_id, "type": "access", "iat": 1700000000, "exp": 9999999999},
        "completely-different-secret-key-at-least-32-chars",
        algorithm="HS256",
    )
    assert (
        client.get(
            "/api/users/me",
            headers={"Authorization": f"Bearer {forged_token}"},
        ).status_code
        == 401
    )

    # Expired token
    expired_token, _ = create_access_token(
        subject=user_id,
        expires_delta=timedelta(seconds=-10),
    )
    assert (
        client.get(
            "/api/users/me",
            headers={"Authorization": f"Bearer {expired_token}"},
        ).status_code
        == 401
    )


def test_protected_endpoint_with_valid_token_and_user_isolation(
    auth_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = auth_env

    alice_resp = client.post(
        "/api/auth/register",
        json=_register_payload(
            email="alice@example.com",
            city="Bengaluru",
            dietary_preference="veg",
            allergens=["peanut"],
        ),
    )
    bob_resp = client.post(
        "/api/auth/register",
        json=_register_payload(
            email="bob@example.com",
            city="Mumbai",
            dietary_preference="nonveg",
            allergens=["shellfish"],
        ),
    )
    alice_id = alice_resp.json()["id"]
    bob_id = bob_resp.json()["id"]

    alice_token = _login(client, "alice@example.com", "StrongPass123!")
    bob_token = _login(client, "bob@example.com", "StrongPass123!")
    alice_headers = {"Authorization": f"Bearer {alice_token}"}
    bob_headers = {"Authorization": f"Bearer {bob_token}"}

    # Each user sees only their own profile
    assert client.get("/api/users/me", headers=alice_headers).json()["id"] == alice_id
    assert client.get("/api/users/me", headers=bob_headers).json()["id"] == bob_id

    # No direct access route by another user's ID
    assert client.get(f"/api/users/{bob_id}", headers=alice_headers).status_code == 404

    # Attempting mass-assignment of another user's ID/email/password hash is rejected
    for forbidden_payload in (
        {"id": bob_id, "city": "Delhi"},
        {"email": "bob@example.com"},
        {"hashed_password": "fake"},
    ):
        assert (
            client.put("/api/users/me", json=forbidden_payload, headers=alice_headers).status_code
            == 422
        )

    # Updating Alice does not affect Bob
    upd = client.put("/api/users/me", json={"city": "Pune"}, headers=alice_headers)
    assert upd.status_code == 200
    assert upd.json()["id"] == alice_id
    assert upd.json()["city"] == "Pune"

    bob_after = client.get("/api/users/me", headers=bob_headers).json()
    assert bob_after["city"] == "Mumbai"
    assert bob_after["dietary_preference"] == "nonveg"
    assert bob_after["allergens"] == ["shellfish"]


def test_profile_update_and_validation(
    auth_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = auth_env
    client.post("/api/auth/register", json=_register_payload())
    token = _login(client, "alice@example.com", "StrongPass123!")
    headers = {"Authorization": f"Bearer {token}"}

    # Valid partial update keeps allergens separate from dietary_preference
    updated = client.put(
        "/api/users/me",
        json={
            "full_name": "Alice K.",
            "delivery_address": None,
            "dietary_preference": "eggetarian",
            "allergens": ["Gluten", "soy", "gluten"],
            "default_budget_inr": 800,
        },
        headers=headers,
    )
    assert updated.status_code == 200
    data = updated.json()
    assert data["full_name"] == "Alice K."
    assert data["delivery_address"] is None
    assert data["city"] == "Bengaluru"
    assert data["dietary_preference"] == "eggetarian"
    assert data["allergens"] == ["gluten", "soy"]
    assert data["default_budget_inr"] == 800
    assert "hashed_password" not in data

    # Invalid updates rejected
    invalid_updates = [
        {"dietary_preference": "vegan"},
        {"dietary_preference": None},
        {"default_budget_inr": 0},
        {"default_budget_inr": -100},
        {"default_budget_inr": True},
        {"default_budget_inr": None},
        {"city": "   "},
        {"city": None},
        {"allergens": ["peanut", "  "]},
        {"allergens": None},
    ]
    for bad in invalid_updates:
        resp = client.put("/api/users/me", json=bad, headers=headers)
        assert resp.status_code == 422, f"Expected 422 for payload {bad}, got {resp.status_code}"

    # Invalid registration payloads rejected
    assert (
        client.post(
            "/api/auth/register",
            json=_register_payload(email="not-an-email"),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/register",
            json=_register_payload(email="short@example.com", password="short"),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/register",
            json=_register_payload(email="long@example.com", password="a" * 73),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/register",
            json=_register_payload(email="diet@example.com", dietary_preference="keto"),
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/auth/register",
            json=_register_payload(email="budget@example.com", default_budget_inr=0),
        ).status_code
        == 422
    )


def test_production_requires_jwt_secret_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("JWT_SECRET_KEY", "")
    get_settings.cache_clear()

    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY must be configured"):
        create_access_token(subject="user-123")

    get_settings.cache_clear()
