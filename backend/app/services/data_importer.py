"""Repeatable, transactional dataset importer for restaurants and dishes."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.schemas.dish import DishImportSchema
from app.schemas.restaurant import RestaurantImportSchema

logger = logging.getLogger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)

_RESTAURANT_FIELDS = (
    "name",
    "city",
    "cuisine",
    "description",
    "lat",
    "lng",
    "rating",
    "open_hours",
    "is_open",
    "price_band",
)

_DISH_FIELDS = (
    "restaurant_id",
    "name",
    "veg_type",
    "jain_friendly",
    "spice_level",
    "allergens",
    "price",
    "prep_minutes",
    "rating",
)


@dataclass
class EntityImportCounts:
    """Tracks import outcomes for a single entity type."""

    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    rejected: int = 0


@dataclass
class ImportReport:
    """Summary returned after importing restaurants and dishes."""

    restaurants: EntityImportCounts = field(default_factory=EntityImportCounts)
    dishes: EntityImportCounts = field(default_factory=EntityImportCounts)
    errors: list[str] = field(default_factory=list)

    @property
    def total_rejected(self) -> int:
        return self.restaurants.rejected + self.dishes.rejected

    def format_summary(self) -> str:
        """Return a human-readable summary string."""
        lines = [
            "Import Summary:",
            (
                "  Restaurants - "
                f"inserted: {self.restaurants.inserted}, "
                f"updated: {self.restaurants.updated}, "
                f"unchanged: {self.restaurants.unchanged}, "
                f"rejected: {self.restaurants.rejected}"
            ),
            (
                "  Dishes      - "
                f"inserted: {self.dishes.inserted}, "
                f"updated: {self.dishes.updated}, "
                f"unchanged: {self.dishes.unchanged}, "
                f"rejected: {self.dishes.rejected}"
            ),
        ]
        if self.errors:
            lines.append(f"  Errors ({len(self.errors)}):")
            for err in self.errors:
                lines.append(f"    - {err}")
        return "\n".join(lines)


class DatasetImportError(RuntimeError):
    """Raised when a dataset import fails or is aborted in strict mode."""

    def __init__(self, message: str, report: ImportReport | None = None) -> None:
        super().__init__(message)
        self.report = report


def _load_json_list(path: Path, label: str) -> list[Any]:
    if not path.is_file():
        raise DatasetImportError(f"{label} file not found: {path}")

    try:
        raw_text = path.read_text(encoding="utf-8")
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise DatasetImportError(
            f"Malformed JSON in {label} file ({path}): {exc.msg} "
            f"at line {exc.lineno}, column {exc.colno}."
        ) from exc
    except OSError as exc:
        raise DatasetImportError(f"Unable to read {label} file ({path}): {exc}") from exc

    if not isinstance(data, list):
        raise DatasetImportError(
            f"Invalid {label} payload in {path}: expected a JSON array, "
            f"got {type(data).__name__}."
        )
    return data


def _format_validation_error(
    label: str,
    index: int,
    raw_record: dict[str, Any],
    exc: ValidationError,
) -> str:
    record_id = raw_record.get("id", "<missing>")
    details = []
    for err in exc.errors():
        loc = ".".join(str(part) for part in err.get("loc", ())) or "<root>"
        details.append(f"{loc}: {err.get('msg', 'invalid value')}")
    return f"{label}[{index}] (id={record_id!r}): " + "; ".join(details)


def _validate_records(
    raw_records: list[Any],
    schema: type[SchemaT],
    label: str,
    counts: EntityImportCounts,
    errors: list[str],
) -> list[SchemaT]:
    validated: list[SchemaT] = []
    seen_ids: set[str] = set()

    for index, raw in enumerate(raw_records):
        if not isinstance(raw, dict):
            counts.rejected += 1
            errors.append(
                f"{label}[{index}]: expected a JSON object, got {type(raw).__name__}."
            )
            continue

        try:
            record = schema.model_validate(raw)
        except ValidationError as exc:
            counts.rejected += 1
            errors.append(_format_validation_error(label, index, raw, exc))
            continue

        record_id = getattr(record, "id")
        if record_id in seen_ids:
            counts.rejected += 1
            errors.append(
                f"{label}[{index}] (id={record_id!r}): duplicate ID in input file."
            )
            continue

        seen_ids.add(record_id)
        validated.append(record)

    return validated


def _apply_updates(instance: Any, record: BaseModel, fields: tuple[str, ...]) -> bool:
    """Update ORM instance attributes when values differ; return True if changed."""
    changed = False
    for field_name in fields:
        new_value = getattr(record, field_name)
        if field_name == "allergens":
            new_value = list(new_value)
        current_value = getattr(instance, field_name)
        if current_value != new_value:
            setattr(instance, field_name, new_value)
            changed = True
    return changed


def import_dataset(
    session: Session,
    restaurants_path: Path,
    dishes_path: Path,
    *,
    strict: bool = False,
) -> ImportReport:
    """Validate and atomically import restaurants and dishes into the database.

    Restaurants are always imported before dishes. Repeated runs upsert by
    exact original string ID without creating duplicates.

    Args:
        session: Active SQLAlchemy session.
        restaurants_path: Path to ``restaurants.json``.
        dishes_path: Path to ``dishes.json``.
        strict: When True, abort and roll back if any record is rejected.

    Returns:
        An ``ImportReport`` containing inserted, updated, unchanged, and
        rejected counts alongside any clear error messages.
    """
    report = ImportReport()

    logger.info(
        "Starting dataset import (restaurants=%s, dishes=%s, strict=%s).",
        restaurants_path,
        dishes_path,
        strict,
    )

    raw_restaurants = _load_json_list(restaurants_path, "restaurants")
    raw_dishes = _load_json_list(dishes_path, "dishes")

    # 1. Validate all restaurant records before touching the database.
    valid_restaurants = _validate_records(
        raw_restaurants,
        RestaurantImportSchema,
        "restaurants",
        report.restaurants,
        report.errors,
    )

    # 2. Validate all dish records before touching the database.
    valid_dishes = _validate_records(
        raw_dishes,
        DishImportSchema,
        "dishes",
        report.dishes,
        report.errors,
    )

    # 3. Check restaurant references against incoming batch and existing DB rows.
    existing_restaurant_ids = set(session.scalars(select(Restaurant.id)).all())
    known_restaurant_ids = existing_restaurant_ids | {r.id for r in valid_restaurants}

    referenced_dishes: list[DishImportSchema] = []
    for dish in valid_dishes:
        if dish.restaurant_id not in known_restaurant_ids:
            report.dishes.rejected += 1
            report.errors.append(
                f"dishes (id={dish.id!r}): missing restaurant reference "
                f"{dish.restaurant_id!r}."
            )
            continue
        referenced_dishes.append(dish)

    if strict and report.total_rejected > 0:
        session.rollback()
        raise DatasetImportError(
            f"Strict import aborted with {report.total_rejected} rejected record(s). "
            "No changes were committed.",
            report=report,
        )

    # 4. Perform all writes inside a single transaction (restaurants first).
    try:
        existing_restaurants = {
            row.id: row for row in session.scalars(select(Restaurant)).all()
        }

        for r_data in valid_restaurants:
            existing = existing_restaurants.get(r_data.id)
            if existing is None:
                session.add(Restaurant(**r_data.model_dump()))
                report.restaurants.inserted += 1
            elif _apply_updates(existing, r_data, _RESTAURANT_FIELDS):
                report.restaurants.updated += 1
            else:
                report.restaurants.unchanged += 1

        # Flush restaurants first so foreign keys exist before inserting dishes.
        session.flush()

        existing_dishes = {row.id: row for row in session.scalars(select(Dish)).all()}

        for d_data in referenced_dishes:
            existing = existing_dishes.get(d_data.id)
            if existing is None:
                payload = d_data.model_dump()
                payload["allergens"] = list(payload["allergens"])
                session.add(Dish(**payload))
                report.dishes.inserted += 1
            elif _apply_updates(existing, d_data, _DISH_FIELDS):
                report.dishes.updated += 1
            else:
                report.dishes.unchanged += 1

        session.commit()
    except Exception as exc:
        session.rollback()
        logger.exception("Dataset import transaction failed; rolled back all changes.")
        if isinstance(exc, DatasetImportError):
            raise
        raise DatasetImportError(
            f"Database transaction failed during import; rolled back all changes: {exc}",
            report=report,
        ) from exc

    logger.info(
        "Dataset import completed | restaurants(ins=%d, upd=%d, unc=%d, rej=%d) | "
        "dishes(ins=%d, upd=%d, unc=%d, rej=%d)",
        report.restaurants.inserted,
        report.restaurants.updated,
        report.restaurants.unchanged,
        report.restaurants.rejected,
        report.dishes.inserted,
        report.dishes.updated,
        report.dishes.unchanged,
        report.dishes.rejected,
    )
    return report
