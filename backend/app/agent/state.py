"""Typed LangGraph conversation state for the Twiggy Genie agent."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class GenieAgentState(TypedDict):
    """Typed agent state keeping persistent profile separate from session state."""

    user_id: str
    conversation_id: str
    messages: Annotated[list[AnyMessage], add_messages]
    user_profile: dict[str, Any]
    session_constraints: dict[str, Any]
    selected_restaurant: dict[str, Any] | None
    selected_dishes: list[dict[str, Any]]
    cart_summary: dict[str, Any] | None
    pending_confirmation_id: str | None
    pending_high_value_confirmation: bool
    pending_preview: dict[str, Any] | None
    awaiting_clarification: bool
    awaiting_user_approval: bool
    last_tool_result: dict[str, Any] | None
    tool_trace: list[dict[str, Any]]
    order_id: str | None


PERSISTED_STATE_KEYS = (
    "session_constraints",
    "selected_restaurant",
    "selected_dishes",
    "cart_summary",
    "pending_confirmation_id",
    "pending_high_value_confirmation",
    "pending_preview",
    "awaiting_clarification",
    "awaiting_user_approval",
    "last_tool_result",
    "order_id",
)


def default_session_state() -> dict[str, Any]:
    """Return clean initial non-secret session state."""
    return {
        "session_constraints": {},
        "selected_restaurant": None,
        "selected_dishes": [],
        "cart_summary": None,
        "pending_confirmation_id": None,
        "pending_high_value_confirmation": False,
        "pending_preview": None,
        "awaiting_clarification": False,
        "awaiting_user_approval": False,
        "last_tool_result": None,
        "order_id": None,
    }


def extract_persisted_state(state: GenieAgentState) -> dict[str, Any]:
    """Extract only non-secret, JSON-serializable session fields for DB storage."""
    return {key: state.get(key) for key in PERSISTED_STATE_KEYS}
