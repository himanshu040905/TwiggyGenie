"""Tests for dataset importing, relational integrity, and catalog API routes."""

from __future__ import annotations

import json
from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, get_db, init_db
from app.main import create_app
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.services.data_importer import DatasetImportError, import_dataset


@pytest.fixture()
def db_env(
    tmp_path: Path,
) -> Generator[tuple[sessionmaker[Session], TestClient], None, None]:
    db_path = tmp_path / "test_importer.db"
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


def _write_json(path: Path, data: object) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _real_dataset_paths() -> tuple[Path, Path]:
    settings = get_settings()
    return settings.restaurants_path, settings.dishes_path


def test_real_dataset_import_counts_and_exact_ids(
    db_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, _ = db_env
    restaurants_path, dishes_path = _real_dataset_paths()

    raw_restaurants = json.loads(restaurants_path.read_text(encoding="utf-8"))
    raw_dishes = json.loads(dishes_path.read_text(encoding="utf-8"))

    with session_factory() as session:
        report = import_dataset(session, restaurants_path, dishes_path, strict=True)

        assert report.restaurants.inserted == 120
        assert report.restaurants.updated == 0
        assert report.restaurants.rejected == 0
        assert report.dishes.inserted == 3000
        assert report.dishes.updated == 0
        assert report.dishes.rejected == 0

        db_restaurant_ids = set(session.scalars(select(Restaurant.id)).all())
        db_dish_ids = set(session.scalars(select(Dish.id)).all())

        assert len(db_restaurant_ids) == 120
        assert len(db_dish_ids) == 3000
        assert db_restaurant_ids == {item["id"] for item in raw_restaurants}
        assert db_dish_ids == {item["id"] for item in raw_dishes}

        # Verify spice_level 0 records are preserved (actual dataset has 0..5).
        spice_zero_count = session.scalar(
            select(func.count(Dish.id)).where(Dish.spice_level == 0)
        )
        assert spice_zero_count == 430

        # Verify allergens are stored as Python lists of strings.
        d0003 = session.get(Dish, "D0003")
        assert d0003 is not None
        assert d0003.allergens == ["gluten", "tree_nut"]

        # Verify description text (including prompt-injection strings) is stored verbatim.
        r007 = session.get(Restaurant, "R007")
        raw_r007 = next(r for r in raw_restaurants if r["id"] == "R007")
        assert r007 is not None
        assert r007.description == raw_r007["description"]


def test_restaurant_dish_relationships(
    db_env: tuple[sessionmaker[Session], TestClient],
) -> None:
    session_factory, _ = db_env
    restaurants_path, dishes_path = _real_dataset_paths()

    with session_factory() as session:
        import_dataset(session, restaurants_path, dishes_path, strict=True)

        r001 = session.get(Restaurant, "R001")
        assert r001 is not None
        assert len(r001.dishes) == 25
        assert r001.dishes[0].id == "D0001"
        assert all(dish.restaurant_id == "R001" for dish in r001.dishes)

        d0001 = session.get(Dish, "D0001")
        assert d0001 is not None
        assert d0001.restaurant.id == "R001"
        assert d0001.restaurant.name == r001.name


def test_duplicate_import_is_idempotent_and_updates_changes(
    db_env: tuple[sessionmaker[Session], TestClient],
    tmp_path: Path,
) -> None:
    session_factory, _ = db_env
    restaurants_path, dishes_path = _real_dataset_paths()

    with session_factory() as session:
        first = import_dataset(session, restaurants_path, dishes_path, strict=True)
        assert first.restaurants.inserted == 120
        assert first.dishes.inserted == 3000

        second = import_dataset(session, restaurants_path, dishes_path, strict=True)
        assert second.restaurants.inserted == 0
        assert second.restaurants.updated == 0
        assert second.restaurants.unchanged == 120
        assert second.dishes.inserted == 0
        assert second.dishes.updated == 0
        assert second.dishes.unchanged == 3000

        assert session.scalar(select(func.count(Restaurant.id))) == 120
        assert session.scalar(select(func.count(Dish.id))) == 3000

        # Modify one dish and re-import to verify upsert update path.
        modified_dishes = json.loads(dishes_path.read_text(encoding="utf-8"))
        modified_dishes[0]["price"] = modified_dishes[0]["price"] + 15
        mod_dishes_path = _write_json(tmp_path / "dishes_mod.json", modified_dishes)

        third = import_dataset(session, restaurants_path, mod_dishes_path, strict=True)
        assert third.dishes.inserted == 0
        assert third.dishes.updated == 1
        assert third.dishes.unchanged == 2999
        assert session.scalar(select(func.count(Dish.id))) == 3000


def test_importer_rejects_malformed_and_missing_references(
    db_env: tuple[sessionmaker[Session], TestClient],
    tmp_path: Path,
) -> None:
    session_factory, _ = db_env

    restaurants = [
        {
            "id": "R900",
            "name": "Valid Kitchen",
            "city": "Pune",
            "cuisine": "Healthy",
            "description": "Fresh salads.",
            "lat": 18.52,
            "lng": 73.85,
            "rating": 4.4,
            "open_hours": "10:00-22:00",
            "is_open": True,
            "price_band": 2,
        },
        {
            "id": "R901",
            "name": "Bad Extra Field",
            "city": "Pune",
            "cuisine": "Healthy",
            "description": "Oops.",
            "lat": 18.52,
            "lng": 73.85,
            "rating": 4.4,
            "open_hours": "10:00-22:00",
            "is_open": True,
            "price_band": 2,
            "unexpected": "nope",
        },
    ]
    dishes = [
        {
            "id": "D9001",
            "restaurant_id": "R900",
            "name": "Garden Bowl",
            "veg_type": "veg",
            "jain_friendly": True,
            "spice_level": 0,
            "allergens": [],
            "price": 250,
            "prep_minutes": 15,
            "rating": 4.5,
        },
        {
            "id": "D9002",
            "restaurant_id": "R999",
            "name": "Ghost Dish",
            "veg_type": "veg",
            "jain_friendly": True,
            "spice_level": 1,
            "allergens": [],
            "price": 190,
            "prep_minutes": 12,
            "rating": 4.0,
        },
        {
            "id": "D9003",
            "restaurant_id": "R900",
            "name": "Bool Price Dish",
            "veg_type": "veg",
            "jain_friendly": True,
            "spice_level": 1,
            "allergens": [],
            "price": True,
            "prep_minutes": 12,
            "rating": 4.0,
        },
    ]

    r_path = _write_json(tmp_path / "r.json", restaurants)
    d_path = _write_json(tmp_path / "d.json", dishes)

    # Strict mode must roll back completely with zero partial writes.
    with session_factory() as session:
        with pytest.raises(DatasetImportError) as exc_info:
            import_dataset(session, r_path, d_path, strict=True)
        assert exc_info.value.report is not None
        assert exc_info.value.report.restaurants.rejected == 1
        assert exc_info.value.report.dishes.rejected == 2
        assert session.scalar(select(func.count(Restaurant.id))) == 0
        assert session.scalar(select(func.count(Dish.id))) == 0

    # Non-strict mode imports only valid rows and reports clear rejection errors.
    with session_factory() as session:
        report = import_dataset(session, r_path, d_path, strict=False)
        assert report.restaurants.inserted == 1
        assert report.restaurants.rejected == 1
        assert report.dishes.inserted == 1
        assert report.dishes.rejected == 2
        assert any("unexpected" in err for err in report.errors)
        assert any("missing restaurant reference 'R999'" in err for err in report.errors)
        assert any("Boolean values are not valid numbers" in err for err in report.errors)


def test_api_menu_stats_and_filters(
    db_env: tuple[sessionmaker[Session], TestClient],
    tmp_path: Path,
) -> None:
    session_factory, client = db_env
    restaurants_path, dishes_path = _real_dataset_paths()

    with session_factory() as session:
        import_dataset(session, restaurants_path, dishes_path, strict=True)

    # /api/stats
    stats_resp = client.get("/api/stats")
    assert stats_resp.status_code == 200
    stats = stats_resp.json()
    assert stats["restaurant_count"] == 120
    assert stats["dish_count"] == 3000
    assert stats["cities"] == [
        "Bengaluru",
        "Chennai",
        "Delhi",
        "Hyderabad",
        "Mumbai",
        "Pune",
    ]
    assert stats["cuisines"] == [
        "Biryani",
        "Chinese",
        "Desserts",
        "Healthy",
        "North Indian",
        "Seafood",
        "South Indian",
        "Street Food",
    ]

    # /api/restaurants/{restaurant_id}
    detail_resp = client.get("/api/restaurants/R001")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["id"] == "R001"
    assert client.get("/api/restaurants/R999").status_code == 404

    # /api/restaurants/{restaurant_id}/menu
    menu_resp = client.get("/api/restaurants/R001/menu")
    assert menu_resp.status_code == 200
    menu = menu_resp.json()
    assert len(menu) == 25
    assert menu[0]["id"] == "D0001"
    assert menu[0]["restaurant_id"] == "R001"
    assert client.get("/api/restaurants/R999/menu").status_code == 404

    # Filter by city (case-insensitive)
    city_resp = client.get("/api/restaurants", params={"city": "bengaluru"})
    assert city_resp.status_code == 200
    city_items = city_resp.json()
    assert len(city_items) > 0
    assert all(item["city"] == "Bengaluru" for item in city_items)

    # Filter by cuisine (case-insensitive)
    cuisine_resp = client.get("/api/restaurants", params={"cuisine": "south indian"})
    assert cuisine_resp.status_code == 200
    cuisine_items = cuisine_resp.json()
    assert len(cuisine_items) > 0
    assert all(item["cuisine"] == "South Indian" for item in cuisine_items)

    # Combined filters
    combo_resp = client.get(
        "/api/restaurants",
        params={
            "city": "Bengaluru",
            "cuisine": "South Indian",
            "min_rating": 4.0,
            "max_price_band": 2,
        },
    )
    assert combo_resp.status_code == 200
    combo_items = combo_resp.json()
    assert any(item["id"] == "R001" for item in combo_items)
    assert all(
        item["city"] == "Bengaluru"
        and item["cuisine"] == "South Indian"
        and item["rating"] >= 4.0
        and item["price_band"] <= 2
        for item in combo_items
    )

    # Verify strict vegetarian_only behavior on real dataset (0 strictly veg-only)
    veg_real = client.get("/api/restaurants", params={"vegetarian_only": True})
    assert veg_real.status_code == 200
    assert veg_real.json() == []

    # Add a synthetic strictly-veg restaurant in this isolated test DB only
    veg_r = _write_json(
        tmp_path / "veg_r.json",
        [
            {
                "id": "R950",
                "name": "Pure Veg Test Kitchen",
                "city": "Pune",
                "cuisine": "Healthy",
                "description": "Test record.",
                "lat": 18.52,
                "lng": 73.85,
                "rating": 4.8,
                "open_hours": "10:00-22:00",
                "is_open": True,
                "price_band": 1,
            }
        ],
    )
    veg_d = _write_json(
        tmp_path / "veg_d.json",
        [
            {
                "id": "D9501",
                "restaurant_id": "R950",
                "name": "Sprouts Salad",
                "veg_type": "veg",
                "jain_friendly": True,
                "spice_level": 1,
                "allergens": [],
                "price": 180,
                "prep_minutes": 10,
                "rating": 4.6,
            }
        ],
    )
    with session_factory() as session:
        import_dataset(session, veg_r, veg_d, strict=True)

    veg_after = client.get("/api/restaurants", params={"vegetarian_only": True})
    assert veg_after.status_code == 200
    assert [r["id"] for r in veg_after.json()] == ["R950"]
