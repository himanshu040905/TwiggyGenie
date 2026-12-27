"""Reusable dietary and allergen safety policy service.

Rules:
- ``veg``: only dishes with ``veg_type == 'veg'``.
- ``jain``: only dishes with ``veg_type == 'veg'`` AND ``jain_friendly is True``.
  Never infer Jain suitability from vegetarian status alone.
- ``eggetarian``: ``veg`` and ``egg`` dishes; exclude ``nonveg``.
- ``nonveg``: all valid diet categories (``veg``, ``egg``, ``nonveg``) allowed.
- Allergens: exclude dishes containing any allergen from the user's profile.
  Treat missing, malformed, or unknown allergen metadata conservatively—never
  claim a dish is allergen-safe when metadata is incomplete.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from app.models.dish import Dish

ALLOWED_DIET_TYPES = frozenset({"veg", "egg", "nonveg"})
ALLOWED_USER_DIETS = frozenset({"veg", "jain", "eggetarian", "nonveg"})
_UNKNOWN_ALLERGEN_MARKERS = frozenset({"unknown", "unspecified", "tbd", "n/a", "na", "?"})
_ALLERGEN_ALIASES = {
    "eggs": "egg",
    "peanuts": "peanut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree_nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "shellfishes": "shellfish",
    "soya": "soy",
    "gluten-containing": "gluten",
}


@dataclass(frozen=True)
class PolicyEvaluation:
    """Result of evaluating a dish against a user's dietary and allergen profile."""

    allowed: bool
    diet_ok: bool
    allergen_ok: bool
    metadata_complete: bool
    reasons: list[str] = field(default_factory=list)
    conflicting_allergens: list[str] = field(default_factory=list)


def _canonicalize_allergen(raw: str) -> str:
    cleaned = raw.strip().lower()
    return _ALLERGEN_ALIASES.get(cleaned, cleaned)


def normalize_allergens(allergens: Iterable[str] | None) -> list[str]:
    """Return lowercase, trimmed, canonicalized, deduplicated allergen names."""
    if allergens is None:
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in allergens:
        if not isinstance(item, str):
            continue
        cleaned = _canonicalize_allergen(item)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


def _inspect_dish_allergens(raw_allergens: object) -> tuple[bool, set[str], str | None]:
    """Validate dish allergen metadata conservatively.

    Returns ``(is_complete, normalized_set, error_reason)``.
    """
    if raw_allergens is None or not isinstance(raw_allergens, list):
        return (
            False,
            set(),
            "Allergen metadata is missing or invalid; cannot confirm safety.",
        )

    normalized: set[str] = set()
    for entry in raw_allergens:
        if not isinstance(entry, str) or not entry.strip():
            return (
                False,
                set(),
                "Allergen metadata contains invalid entries; cannot confirm safety.",
            )
        cleaned = _canonicalize_allergen(entry)
        if cleaned in _UNKNOWN_ALLERGEN_MARKERS:
            return (
                False,
                set(),
                "Allergen metadata is marked unknown; cannot confirm safety.",
            )
        normalized.add(cleaned)

    return True, normalized, None


def evaluate_dish_safety(
    dish: Dish,
    *,
    dietary_preference: str | None = None,
    user_allergens: Iterable[str] | None = None,
) -> PolicyEvaluation:
    """Evaluate whether a dish satisfies dietary and allergen safety rules."""
    reasons: list[str] = []
    diet_ok = True
    allergen_ok = True
    metadata_complete = True
    conflicts: list[str] = []

    # 1. Dietary check
    if dietary_preference is not None:
        pref = dietary_preference.strip().lower()
        dish_veg_type = (dish.veg_type or "").strip().lower() if isinstance(dish.veg_type, str) else ""

        if pref not in ALLOWED_USER_DIETS:
            diet_ok = False
            reasons.append(f"Unsupported dietary preference '{dietary_preference}'.")
        elif dish_veg_type not in ALLOWED_DIET_TYPES:
            diet_ok = False
            metadata_complete = False
            reasons.append("Dish diet metadata is missing or invalid.")
        elif pref == "veg" and dish_veg_type != "veg":
            diet_ok = False
            reasons.append(
                f"Dish '{dish.name}' is '{dish_veg_type}' and does not satisfy 'veg' preference."
            )
        elif pref == "jain":
            if dish_veg_type != "veg":
                diet_ok = False
                reasons.append(
                    f"Dish '{dish.name}' is '{dish_veg_type}' and does not satisfy 'jain' preference."
                )
            elif dish.jain_friendly is not True:
                diet_ok = False
                metadata_complete = metadata_complete and (dish.jain_friendly is False)
                reasons.append(
                    f"Dish '{dish.name}' is not verified Jain-friendly."
                )
        elif pref == "eggetarian" and dish_veg_type == "nonveg":
            diet_ok = False
            reasons.append(
                f"Dish '{dish.name}' is 'nonveg' and does not satisfy 'eggetarian' preference."
            )

    # 2. Allergen check (conservative on missing/unknown metadata)
    required_exclusions = set(normalize_allergens(user_allergens))
    allergen_meta_ok, dish_allergens, meta_error = _inspect_dish_allergens(dish.allergens)
    if not allergen_meta_ok:
        metadata_complete = False
        if required_exclusions:
            allergen_ok = False
            reasons.append(meta_error or "Allergen metadata is incomplete.")
    elif required_exclusions:
        conflicts = sorted(required_exclusions & dish_allergens)
        if conflicts:
            allergen_ok = False
            reasons.append(
                f"Dish '{dish.name}' contains restricted allergen(s): {', '.join(conflicts)}."
            )

    return PolicyEvaluation(
        allowed=diet_ok and allergen_ok,
        diet_ok=diet_ok,
        allergen_ok=allergen_ok,
        metadata_complete=metadata_complete,
        reasons=reasons,
        conflicting_allergens=conflicts,
    )


def filter_dishes_by_policy(
    dishes: Iterable[Dish],
    *,
    dietary_preference: str | None = None,
    user_allergens: Iterable[str] | None = None,
) -> list[Dish]:
    """Filter dishes, keeping only those that satisfy dietary and allergen rules."""
    if dietary_preference is None and not normalize_allergens(user_allergens):
        return list(dishes)

    return [
        dish
        for dish in dishes
        if evaluate_dish_safety(
            dish,
            dietary_preference=dietary_preference,
            user_allergens=user_allergens,
        ).allowed
    ]
