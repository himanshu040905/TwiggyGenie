"""Tests for restaurant discovery, dietary/allergen policy, and cart management."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, get_db, init_db
from app.main import create_app
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.services.data_importer import import_dataset
from app.services.policy import evaluate_dish_safety

TEST_JWT_SECRET = "test-secret-key-for-cart-tests-at-least-32-chars"


@pytest.fixture()
def app_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[sessionmaker[Session], TestClient], None, None]:
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENV", "test")
    get_settings.cache_clear()

    db_path = tmp_path / "test_discovery_cart.db"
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


def _create_user_and_headers(
    client: TestClient,
    *,
    email: str,
    dietary_preference: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
) -> tuple[str, dict[str, str]]:
    reg = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "city": city,
            "dietary_preference": dietary_preference,
            "allergens": [] if allergens is None else allergens,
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
    token = login.json()["access_token"]
    return user_id, {"Authorization": f"Bearer {token}"}


def test_discovery_eta_coordinate_and_city_fallback(
    app_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = app_env

    # City fallback when coordinates are omitted
    fallback_resp = client.get(
        "/api/restaurants",
        params={"city": "Bengaluru", "max_eta_minutes": 35},
    )
    assert fallback_resp.status_code == 200
    fallback_items = fallback_resp.json()
    assert len(fallback_items) > 0
    assert all(item["eta_source"] == "city_fallback" for item in fallback_items)
    assert all(item["estimated_eta_minutes"] <= 35 for item in fallback_items)

    # Coordinate-based ETA near R001 (13.04221, 77.61355)
    coord_resp = client.get(
        "/api/restaurants",
        params={
            "city": "Bengaluru",
            "user_lat": 13.04221,
            "user_lng": 77.61355,
            "max_eta_minutes": 25,
        },
    )
    assert coord_resp.status_code == 200
    coord_items = coord_resp.json()
    r001 = next(item for item in coord_items if item["id"] == "R001")
    assert r001["eta_source"] == "coordinates"
    assert r001["estimated_eta_minutes"] == 15  # min prep 10 + min travel 5

    # Providing only one coordinate is rejected
    bad_coord = client.get("/api/restaurants", params={"user_lat": 13.0})
    assert bad_coord.status_code == 422


def test_menu_dietary_and_allergen_filtering(
    app_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = app_env

    veg_menu = client.get(
        "/api/restaurants/R001/menu",
        params={"dietary_preference": "veg"},
    ).json()
    assert len(veg_menu) > 0
    assert all(dish["veg_type"] == "veg" for dish in veg_menu)

    jain_menu = client.get(
        "/api/restaurants/R001/menu",
        params={"dietary_preference": "jain"},
    ).json()
    assert len(jain_menu) > 0
    assert all(dish["veg_type"] == "veg" and dish["jain_friendly"] is True for dish in jain_menu)
    # D0001 (Mysore Masala Dosa) is veg=True, jain_friendly=False -> must be excluded
    assert all(dish["id"] != "D0001" for dish in jain_menu)

    egg_menu = client.get(
        "/api/restaurants/R001/menu",
        params={"dietary_preference": "eggetarian"},
    ).json()
    assert all(dish["veg_type"] in {"veg", "egg"} for dish in egg_menu)

    # Exclude gluten and tree_nut -> D0003 (Rava Upma) must be excluded
    safe_menu = client.get(
        "/api/restaurants/R001/menu",
        params={"exclude_allergens": ["gluten", "tree_nut"]},
    ).json()
    assert all(dish["id"] != "D0003" for dish in safe_menu)
    assert all(
        not ({"gluten", "tree_nut"} & {a.lower() for a in dish["allergens"]})
        for dish in safe_menu
    )


def test_policy_treats_incomplete_allergen_metadata_conservatively() -> None:
    missing_allergens = SimpleNamespace(
        name="Mystery Curry",
        veg_type="veg",
        jain_friendly=True,
        allergens=None,
    )
    eval_missing = evaluate_dish_safety(
        missing_allergens,  # type: ignore[arg-type]
        dietary_preference="veg",
        user_allergens=["peanut"],
    )
    assert not eval_missing.allowed
    assert not eval_missing.allergen_ok
    assert not eval_missing.metadata_complete

    unknown_allergen = SimpleNamespace(
        name="Unknown Dish",
        veg_type="veg",
        jain_friendly=True,
        allergens=["unknown"],
    )
    eval_unknown = evaluate_dish_safety(
        unknown_allergen,  # type: ignore[arg-type]
        dietary_preference="veg",
        user_allergens=["dairy"],
    )
    assert not eval_unknown.allowed
    assert not eval_unknown.metadata_complete

    # Never infer Jain suitability from vegetarian status alone
    veg_not_jain = SimpleNamespace(
        name="Onion Dosa",
        veg_type="veg",
        jain_friendly=False,
        allergens=[],
    )
    eval_jain = evaluate_dish_safety(
        veg_not_jain,  # type: ignore[arg-type]
        dietary_preference="jain",
        user_allergens=[],
    )
    assert not eval_jain.allowed
    assert not eval_jain.diet_ok


def test_cart_lifecycle_subtotals_and_price_safety(
    app_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, client = app_env
    _, headers = _create_user_and_headers(client, email="cartuser@example.com")

    # Unauthenticated cart access rejected
    assert client.get("/api/cart").status_code == 401

    # Fetch real dish prices from DB
    with session_factory() as session:
        d1 = session.get(Dish, "D0001")
        d5 = session.get(Dish, "D0005")
        assert d1 is not None and d5 is not None
        p1, p5 = d1.price, d5.price

    # Initial empty cart created automatically
    initial = client.get("/api/cart", headers=headers)
    assert initial.status_code == 200
    assert initial.json()["items"] == []
    assert initial.json()["subtotal"] == 0
    assert initial.json()["restaurant_id"] is None

    # Client cannot submit price/subtotal overrides
    tampered = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "unit_price_snapshot": 1},
        headers=headers,
    )
    assert tampered.status_code == 422

    # Non-positive / boolean quantities rejected
    for bad_qty in (0, -2, True):
        assert (
            client.post(
                "/api/cart/items",
                json={"dish_id": "D0001", "quantity": bad_qty},
                headers=headers,
            ).status_code
            == 422
        )

    # Add D0001 qty 2
    add1 = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 2},
        headers=headers,
    )
    assert add1.status_code == 200
    c1 = add1.json()
    assert c1["restaurant_id"] == "R001"
    assert c1["item_count"] == 2
    assert c1["subtotal"] == 2 * p1
    item1_id = c1["items"][0]["id"]

    # Adding same dish increments quantity cleanly
    add1_again = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=headers,
    )
    assert add1_again.status_code == 200
    assert add1_again.json()["items"][0]["quantity"] == 3
    assert add1_again.json()["subtotal"] == 3 * p1

    # Add second dish from same restaurant
    add2 = client.post(
        "/api/cart/items",
        json={"dish_id": "D0005", "quantity": 2},
        headers=headers,
    )
    assert add2.status_code == 200
    c2 = add2.json()
    assert c2["item_count"] == 5
    assert c2["subtotal"] == (3 * p1) + (2 * p5)
    item2_id = next(item["id"] for item in c2["items"] if item["dish_id"] == "D0005")

    # Update quantity of item1
    patched = client.patch(
        f"/api/cart/items/{item1_id}",
        json={"quantity": 1},
        headers=headers,
    )
    assert patched.status_code == 200
    assert patched.json()["subtotal"] == p1 + (2 * p5)

    # Remove item1
    removed1 = client.delete(f"/api/cart/items/{item1_id}", headers=headers)
    assert removed1.status_code == 200
    assert removed1.json()["subtotal"] == 2 * p5
    assert removed1.json()["restaurant_id"] == "R001"

    # Remove last item -> resets restaurant_id
    removed2 = client.delete(f"/api/cart/items/{item2_id}", headers=headers)
    assert removed2.status_code == 200
    assert removed2.json()["items"] == []
    assert removed2.json()["subtotal"] == 0
    assert removed2.json()["restaurant_id"] is None

    # Clear cart endpoint
    client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers)
    cleared = client.delete("/api/cart", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["items"] == []
    assert cleared.json()["subtotal"] == 0
    assert cleared.json()["restaurant_id"] is None


def test_cart_isolation_between_users(
    app_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    _, client = app_env
    alice_id, alice_headers = _create_user_and_headers(client, email="alice.cart@example.com")
    bob_id, bob_headers = _create_user_and_headers(client, email="bob.cart@example.com")

    alice_cart = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 2},
        headers=alice_headers,
    ).json()
    alice_item_id = alice_cart["items"][0]["id"]
    assert alice_cart["user_id"] == alice_id

    bob_cart = client.get("/api/cart", headers=bob_headers).json()
    assert bob_cart["user_id"] == bob_id
    assert bob_cart["items"] == []

    # Bob cannot update or delete Alice's cart item
    assert (
        client.patch(
            f"/api/cart/items/{alice_item_id}",
            json={"quantity": 5},
            headers=bob_headers,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/cart/items/{alice_item_id}",
            headers=bob_headers,
        ).status_code
        == 404
    )

    # Alice's cart remains unchanged
    alice_after = client.get("/api/cart", headers=alice_headers).json()
    assert alice_after["items"][0]["quantity"] == 2


def test_cart_rejects_invalid_dish_closed_restaurant_and_policy_violations(
    app_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, client = app_env

    # Invalid dish ID
    _, open_headers = _create_user_and_headers(client, email="policy@example.com")
    assert (
        client.post(
            "/api/cart/items",
            json={"dish_id": "D9999", "quantity": 1},
            headers=open_headers,
        ).status_code
        == 404
    )

    # Closed restaurant rejection using a real closed restaurant from the dataset
    with session_factory() as session:
        closed_restaurant = session.scalars(
            select(Restaurant).where(Restaurant.is_open.is_(False))
        ).first()
        assert closed_restaurant is not None
        closed_dish = session.scalars(
            select(Dish).where(Dish.restaurant_id == closed_restaurant.id)
        ).first()
        assert closed_dish is not None
        closed_dish_id = closed_dish.id

    closed_resp = client.post(
        "/api/cart/items",
        json={"dish_id": closed_dish_id, "quantity": 1},
        headers=open_headers,
    )
    assert closed_resp.status_code == 409
    assert "closed" in closed_resp.json()["detail"].lower()

    # Veg user cannot add nonveg dish D0002 (Chettinad Chicken)
    _, veg_headers = _create_user_and_headers(
        client,
        email="veg.user@example.com",
        dietary_preference="veg",
    )
    veg_block = client.post(
        "/api/cart/items",
        json={"dish_id": "D0002", "quantity": 1},
        headers=veg_headers,
    )
    assert veg_block.status_code == 422
    assert veg_block.json()["detail"]["code"] == "SAFETY_POLICY_VIOLATION"

    # Jain user cannot add non-Jain veg dish D0001 (Mysore Masala Dosa)
    _, jain_headers = _create_user_and_headers(
        client,
        email="jain.user@example.com",
        dietary_preference="jain",
    )
    jain_block = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=jain_headers,
    )
    assert jain_block.status_code == 422
    assert jain_block.json()["detail"]["code"] == "SAFETY_POLICY_VIOLATION"

    # Jain user CAN add Jain-friendly allergen-safe dish D0005 (Idli Sambar)
    jain_ok = client.post(
        "/api/cart/items",
        json={"dish_id": "D0005", "quantity": 1},
        headers=jain_headers,
    )
    assert jain_ok.status_code == 200

    # User with gluten allergy cannot add D0003 (Rava Upma: gluten, tree_nut)
    _, allergen_headers = _create_user_and_headers(
        client,
        email="glutenfree@example.com",
        dietary_preference="veg",
        allergens=["gluten"],
    )
    allergen_block = client.post(
        "/api/cart/items",
        json={"dish_id": "D0003", "quantity": 1},
        headers=allergen_headers,
    )
    assert allergen_block.status_code == 422
    assert "gluten" in " ".join(allergen_block.json()["detail"]["reasons"]).lower()

    # Eggetarian user cannot add nonveg dish D0002
    _, egg_headers = _create_user_and_headers(
        client,
        email="egg.user@example.com",
        dietary_preference="eggetarian",
    )
    assert (
        client.post(
            "/api/cart/items",
            json={"dish_id": "D0002", "quantity": 1},
            headers=egg_headers,
        ).status_code
        == 422
    )


def test_mixed_restaurant_cart_prevention_and_explicit_replace(
    app_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, client = app_env
    _, headers = _create_user_and_headers(client, email="mixcheck@example.com")

    # Find a dish from a different OPEN restaurant than R001
    with session_factory() as session:
        other_restaurant = session.scalars(
            select(Restaurant).where(Restaurant.id != "R001", Restaurant.is_open.is_(True))
        ).first()
        assert other_restaurant is not None
        other_dish = session.scalars(
            select(Dish).where(Dish.restaurant_id == other_restaurant.id)
        ).first()
        assert other_dish is not None
        other_restaurant_id = other_restaurant.id
        other_dish_id = other_dish.id

    # Seed cart with R001 dish
    first = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=headers,
    )
    assert first.status_code == 200
    assert first.json()["restaurant_id"] == "R001"

    # Attempt to add dish from different restaurant without confirmation
    conflict = client.post(
        "/api/cart/items",
        json={"dish_id": other_dish_id, "quantity": 1},
        headers=headers,
    )
    assert conflict.status_code == 409
    detail = conflict.json()["detail"]
    assert detail["code"] == "DIFFERENT_RESTAURANT_CONFLICT"
    assert detail["requires_confirmation"] is True
    assert detail["current_restaurant_id"] == "R001"
    assert detail["requested_restaurant_id"] == other_restaurant_id

    # Original cart remains untouched
    unchanged = client.get("/api/cart", headers=headers).json()
    assert unchanged["restaurant_id"] == "R001"
    assert [i["dish_id"] for i in unchanged["items"]] == ["D0001"]

    # Explicit confirmation replaces the cart
    replaced = client.post(
        "/api/cart/items",
        json={"dish_id": other_dish_id, "quantity": 2, "replace_cart": True},
        headers=headers,
    )
    assert replaced.status_code == 200
    r_cart = replaced.json()
    assert r_cart["restaurant_id"] == other_restaurant_id
    assert len(r_cart["items"]) == 1
    assert r_cart["items"][0]["dish_id"] == other_dish_id
    assert r_cart["items"][0]["quantity"] == 2
