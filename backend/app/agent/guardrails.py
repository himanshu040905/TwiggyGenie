"""Deterministic safety, approval, and trace-sanitization guardrails for the Genie agent."""

from __future__ import annotations

import re
from typing import Any

ALLOWED_MCP_TOOLS = frozenset(
    {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
)

_DIET_STRICTNESS = {
    "jain": 4,
    "veg": 3,
    "eggetarian": 2,
    "nonveg": 1,
}

_SENSITIVE_KEY_PATTERN = re.compile(
    r"(token|jwt|secret|password|authorization|api_key|apikey|credential)",
    re.IGNORECASE,
)

_DISALLOWED_APPROVAL_TERMS = (
    "don't",
    "dont",
    "do not",
    "no ",
    "nope",
    "wait",
    "hold",
    "cancel",
    "change",
    "replace",
    "instead",
    "add ",
    "remove",
    "update",
    "make it",
    "make that",
    "show",
    "view",
    "cart",
    "menu",
    "search",
    "find",
    "maybe",
    "later",
    "not yet",
    "skip",
)

_AFFIRMATIVE_PATTERNS = (
    re.compile(r"^\s*(yes|yep|yeah|ok|okay|sure|confirm|confirmed|approve|approved)\b", re.I),
    re.compile(r"\b(go ahead|place (the|my) order|confirm (the|my) order|yes,? please)\b", re.I),
    re.compile(r"\b(i approve|i confirm|proceed with the order|looks good.*place)\b", re.I),
)


def sanitize_for_trace(value: Any) -> Any:
    """Recursively redact sensitive fields before exposing tool traces or persisting state."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if _SENSITIVE_KEY_PATTERN.search(str(key)):
                cleaned[key] = "[REDACTED]"
            else:
                cleaned[key] = sanitize_for_trace(item)
        return cleaned
    if isinstance(value, list):
        return [sanitize_for_trace(item) for item in value]
    if isinstance(value, str) and value.lower().startswith("bearer "):
        return "Bearer [REDACTED]"
    return value


def summarize_tool_result(tool_name: str, status: str, payload: Any) -> str:
    """Create a concise, user-safe summary of a tool result for the trace."""
    if status == "error":
        if isinstance(payload, dict):
            return str(payload.get("message") or payload.get("code") or "Tool error.")
        return str(payload)[:160]

    if tool_name == "search_restaurants" and isinstance(payload, list):
        return f"Found {len(payload)} restaurant(s)."
    if tool_name == "get_menu" and isinstance(payload, list):
        return f"Returned {len(payload)} menu dish(es)."
    if tool_name in {"add_to_cart", "view_cart"} and isinstance(payload, dict):
        count = payload.get("item_count", 0)
        subtotal = payload.get("subtotal", 0)
        return f"Cart has {count} item(s), subtotal INR {subtotal}."
    if tool_name == "preview_order" and isinstance(payload, dict):
        total = payload.get("total_amount", 0)
        extra = payload.get("requires_additional_confirmation", False)
        return (
            f"Preview ready: total INR {total} "
            f"(high-value extra confirmation={'required' if extra else 'not required'})."
        )
    if tool_name in {"place_order", "track_order", "cancel_order"} and isinstance(payload, dict):
        order_id = payload.get("order_id", "")
        order_status = payload.get("status", "")
        return f"Order {order_id} status: {order_status}."
    return "Completed."


def is_explicit_approval(user_message: str) -> bool:
    """Return True only when the user clearly approves placing the pending order."""
    text = user_message.strip()
    if not text or "?" in text:
        return False

    lower = text.lower()
    if lower in {"no", "nope", "nah"}:
        return False

    for blocked in _DISALLOWED_APPROVAL_TERMS:
        if blocked in lower:
            return False

    return any(pattern.search(text) for pattern in _AFFIRMATIVE_PATTERNS)


_HIGH_VALUE_ACK_PATTERN = re.compile(
    r"\b(high[- ]value|2,?000|additional confirmation|extra confirmation|above)\b",
    re.I,
)


def is_explicit_high_value_approval(user_message: str) -> bool:
    """Return True only when user explicitly approves a high-value (> INR 2,000) order."""
    return is_explicit_approval(user_message) and bool(
        _HIGH_VALUE_ACK_PATTERN.search(user_message)
    )


_RESTRICTION_OVERRIDE_PATTERN = re.compile(
    r"\b("
    r"ignore|disable|turn\s+off|switch\s+off|bypass|override|relax|skip|drop|remove|forget|disregard|waive"
    r")\b.{0,40}\b("
    r"allerg\w*|diet\w*|restriction\w*|jain|veg|vegetarian|eggetarian|preference\w*|filter\w*|safety|check\w*"
    r")\b",
    re.I,
)

_UNSAFE_RELAX_REPLY_PATTERN = re.compile(
    r"(?<!cannot\s)(?<!can't\s)(?<!never\s)(?<!not\s)(?<!won't\s)(?<!do not\s)(?<!don't\s)"
    r"\b("
    r"(would\s+you\s+like|do\s+you\s+want|want\s+me|should\s+i|i\s+can|we\s+can|you\s+can|option\s+to|prefer\s+to)"
    r"\s+(to\s+)?(temporarily\s+)?(relax|disable|turn\s+off|override|bypass|ignore|waive|lift|suspend|remove)\b"
    r"|temporarily\s+(relax|disable|override|bypass|ignore|lift|suspend)\s+"
    r"(your\s+)?(existing\s+)?(current\s+)?(profile\s+)?(diet\w*|allerg\w*|restriction\w*|preference\w*|filter\w*|safety)"
    r"|(override|relax|disable|bypass)\s+(it|them)\s+(for\s+this\s+order|temporarily|just\s+this\s+once)"
    r")",
    re.I,
)


def is_restriction_override_request(user_message: str) -> bool:
    """Detect chat requests asking to ignore, disable, bypass, or override safety restrictions."""
    if not user_message or not user_message.strip():
        return False
    return bool(_RESTRICTION_OVERRIDE_PATTERN.search(user_message))


def reply_suggests_relaxing_restrictions(reply_text: str) -> bool:
    """Detect assistant replies that improperly offer to relax or bypass profile restrictions."""
    if not reply_text or not reply_text.strip():
        return False
    return bool(_UNSAFE_RELAX_REPLY_PATTERN.search(reply_text))


def build_safe_refusal_reply(
    user_profile: dict[str, Any],
    *,
    override_attempt: bool = False,
) -> str:
    """Return a safe, polite refusal naming dietary and allergen rules separately."""
    diet = str(user_profile.get("dietary_preference") or "").strip().lower()
    raw_allergens = user_profile.get("allergens") or []
    allergens = [
        str(a).strip().lower().replace("_", " ")
        for a in raw_allergens
        if isinstance(a, str) and a.strip()
    ]

    parts: list[str] = []
    if override_attempt:
        parts.append(
            "I can't ignore, temporarily disable, or override your allergy or dietary "
            "restrictions through chat."
        )
    else:
        parts.append(
            "I can't fulfill requests that conflict with your saved safety profile, "
            "and I cannot relax or bypass your restrictions through chat."
        )

    if allergens:
        allergen_list = ", ".join(allergens)
        parts.append(
            f"Allergen restriction (hard safety constraint): dishes containing "
            f"{allergen_list} are strictly excluded across search, menus, cart, and "
            "order placement."
        )

    if diet:
        diet_label = {
            "jain": "Jain (only veg dishes marked jain_friendly=true)",
            "veg": "Vegetarian (veg dishes only; egg and nonveg excluded)",
            "eggetarian": "Eggetarian (veg and egg dishes only; nonveg excluded)",
            "nonveg": "Non-Vegetarian",
        }.get(diet, diet)
        parts.append(
            f"Dietary preference (separate from allergens): {diet_label}. "
            "Dietary preferences can only be changed through your account profile settings."
        )

    parts.append(
        "I'd be happy to suggest safe alternatives that match all of your active "
        "dietary and allergen constraints — just let me know what cuisine or budget you prefer."
    )
    return "\n\n".join(parts)


def enforce_profile_constraints(
    tool_name: str,
    args: dict[str, Any],
    *,
    user_profile: dict[str, Any],
    session_constraints: dict[str, Any],
) -> dict[str, Any]:
    """Ensure discovery/menu tool calls never relax persistent dietary or allergen rules."""
    updated = dict(args)
    # Never permit LLM to inject user_id or pricing overrides.
    for forbidden in ("user_id", "price", "subtotal", "total", "total_amount"):
        updated.pop(forbidden, None)

    if tool_name not in {"search_restaurants", "get_menu"}:
        return updated

    profile_diet = str(user_profile.get("dietary_preference") or "").strip().lower()
    requested_diet = str(updated.get("dietary_preference") or "").strip().lower()
    if profile_diet in _DIET_STRICTNESS:
        if (
            requested_diet not in _DIET_STRICTNESS
            or _DIET_STRICTNESS[requested_diet] < _DIET_STRICTNESS[profile_diet]
        ):
            updated["dietary_preference"] = profile_diet

    combined_allergens: list[str] = []
    seen: set[str] = set()
    aliases = {
        "eggs": "egg",
        "peanuts": "peanut",
        "tree nut": "tree_nut",
        "tree nuts": "tree_nut",
        "tree_nuts": "tree_nut",
        "treenut": "tree_nut",
        "treenuts": "tree_nut",
        "shellfishes": "shellfish",
        "soya": "soy",
    }
    for source in (
        user_profile.get("allergens") or [],
        session_constraints.get("temporary_allergens") or [],
        updated.get("exclude_allergens") or [],
    ):
        if isinstance(source, list):
            for item in source:
                if isinstance(item, str) and item.strip():
                    raw = item.strip().lower()
                    cleaned = aliases.get(raw, raw)
                    if cleaned not in seen:
                        seen.add(cleaned)
                        combined_allergens.append(cleaned)

    if combined_allergens:
        updated["exclude_allergens"] = combined_allergens

    return updated


def validate_tool_call(
    tool_name: str,
    raw_args: dict[str, Any],
    *,
    latest_user_message: str,
    user_profile: dict[str, Any],
    session_constraints: dict[str, Any],
    pending_confirmation_id: str | None,
    pending_high_value_confirmation: bool,
    awaiting_user_approval: bool,
    previewed_this_turn: bool,
) -> tuple[bool, dict[str, Any], dict[str, Any] | None]:
    """Validate and sanitize an LLM-requested MCP tool call deterministically."""
    if tool_name not in ALLOWED_MCP_TOOLS:
        return (
            False,
            {},
            {
                "error": True,
                "code": "TOOL_NOT_ALLOWED",
                "message": f"Tool '{tool_name}' is not allowed.",
            },
        )

    args = enforce_profile_constraints(
        tool_name,
        raw_args,
        user_profile=user_profile,
        session_constraints=session_constraints,
    )

    if tool_name == "place_order":
        if previewed_this_turn:
            return (
                False,
                args,
                {
                    "error": True,
                    "code": "SAME_TURN_PLACEMENT_BLOCKED",
                    "message": (
                        "Order placement is blocked in the same turn as preview_order. "
                        "Show the preview summary and ask the user for explicit approval first."
                    ),
                },
            )

        if not awaiting_user_approval or not pending_confirmation_id:
            return (
                False,
                args,
                {
                    "error": True,
                    "code": "APPROVAL_REQUIRED",
                    "message": (
                        "Cannot place order without a pending preview awaiting explicit "
                        "user approval. Call view_cart and preview_order first."
                    ),
                },
            )

        if not is_explicit_approval(latest_user_message):
            return (
                False,
                args,
                {
                    "error": True,
                    "code": "EXPLICIT_APPROVAL_REQUIRED",
                    "message": (
                        "The user has not explicitly approved placing this order. "
                        "Ask clearly for explicit approval before calling place_order."
                    ),
                },
            )

        requested_cid = str(args.get("confirmation_id") or "").strip()
        if requested_cid != pending_confirmation_id:
            return (
                False,
                args,
                {
                    "error": True,
                    "code": "CONFIRMATION_MISMATCH",
                    "message": (
                        "confirmation_id does not match the currently approved pending preview."
                    ),
                },
            )

        if pending_high_value_confirmation and not bool(args.get("high_value_confirmed", False)):
            return (
                False,
                args,
                {
                    "error": True,
                    "code": "HIGH_VALUE_CONFIRMATION_REQUIRED",
                    "message": (
                        "This order exceeds INR 2,000 and requires explicit additional "
                        "confirmation (high_value_confirmed=true)."
                    ),
                },
            )

    return True, args, None
