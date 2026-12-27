"""User-scoped persistence service for Genie conversations and message history."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.agent.guardrails import sanitize_for_trace
from app.agent.state import GenieAgentState, default_session_state, extract_persisted_state
from app.models.conversation import Conversation, ConversationMessage
from app.models.user import User
from app.schemas.chat import (
    ChatMessageOut,
    ConversationDetailOut,
    ConversationSummaryOut,
)


class ConversationNotFoundError(RuntimeError):
    """Raised when a conversation does not exist or belongs to another user."""


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _derive_title(first_message: str) -> str:
    cleaned = " ".join(first_message.strip().split())
    if len(cleaned) <= 60:
        return cleaned or "New chat"
    return cleaned[:57] + "..."


def get_or_create_conversation(
    db: Session,
    user: User,
    *,
    conversation_id: str | None,
    first_message: str,
) -> Conversation:
    """Return an owned conversation or create a new one scoped to ``user``."""
    if conversation_id is not None:
        stmt = (
            select(Conversation)
            .where(Conversation.id == conversation_id, Conversation.user_id == user.id)
            .options(selectinload(Conversation.messages))
        )
        conversation = db.scalars(stmt).first()
        if conversation is None:
            raise ConversationNotFoundError("Conversation not found.")
        return conversation

    conversation = Conversation(
        user_id=user.id,
        title=_derive_title(first_message),
        state_json=default_session_state(),
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    # Eagerly load empty messages list cleanly.
    stmt = (
        select(Conversation)
        .where(Conversation.id == conversation.id)
        .options(selectinload(Conversation.messages))
    )
    loaded = db.scalars(stmt).first()
    assert loaded is not None
    return loaded


def build_initial_agent_state(
    conversation: Conversation,
    user: User,
    new_user_message: str,
) -> GenieAgentState:
    """Hydrate a typed ``GenieAgentState`` from persisted conversation + live user profile."""
    saved = {**default_session_state(), **(conversation.state_json or {})}
    messages: list[AnyMessage] = []
    for msg in conversation.messages:
        if msg.role == "user":
            messages.append(HumanMessage(content=msg.content))
        else:
            messages.append(AIMessage(content=msg.content))
    messages.append(HumanMessage(content=new_user_message))

    user_profile = {
        "city": user.city,
        "dietary_preference": user.dietary_preference,
        "allergens": list(user.allergens) if isinstance(user.allergens, list) else [],
        "default_budget_inr": user.default_budget_inr,
        "delivery_address": user.delivery_address,
    }

    return GenieAgentState(
        user_id=user.id,
        conversation_id=conversation.id,
        messages=messages,
        user_profile=user_profile,
        session_constraints=saved.get("session_constraints") or {},
        selected_restaurant=saved.get("selected_restaurant"),
        selected_dishes=saved.get("selected_dishes") or [],
        cart_summary=saved.get("cart_summary"),
        pending_confirmation_id=saved.get("pending_confirmation_id"),
        pending_high_value_confirmation=bool(
            saved.get("pending_high_value_confirmation", False)
        ),
        pending_preview=saved.get("pending_preview"),
        awaiting_clarification=bool(saved.get("awaiting_clarification", False)),
        awaiting_user_approval=bool(saved.get("awaiting_user_approval", False)),
        last_tool_result=saved.get("last_tool_result"),
        tool_trace=[],
        order_id=saved.get("order_id"),
    )


def save_turn(
    db: Session,
    conversation: Conversation,
    *,
    user_message: str,
    assistant_reply: str,
    final_state: GenieAgentState,
) -> None:
    """Persist user message, assistant reply, sanitized tool trace, and state snapshot."""
    safe_trace = sanitize_for_trace(final_state.get("tool_trace") or [])
    safe_state = sanitize_for_trace(extract_persisted_state(final_state))

    db.add(
        ConversationMessage(
            conversation_id=conversation.id,
            role="user",
            content=user_message,
            tool_trace_json=[],
        )
    )
    db.add(
        ConversationMessage(
            conversation_id=conversation.id,
            role="assistant",
            content=assistant_reply,
            tool_trace_json=safe_trace if isinstance(safe_trace, list) else [],
        )
    )
    conversation.state_json = safe_state if isinstance(safe_state, dict) else {}
    conversation.updated_at = datetime.now(UTC)
    db.add(conversation)
    db.commit()


def _to_summary(conv: Conversation) -> ConversationSummaryOut:
    state: dict[str, Any] = conv.state_json or {}
    return ConversationSummaryOut(
        id=conv.id,
        title=conv.title,
        awaiting_clarification=bool(state.get("awaiting_clarification", False)),
        awaiting_user_approval=bool(state.get("awaiting_user_approval", False)),
        pending_confirmation_id=state.get("pending_confirmation_id"),
        order_id=state.get("order_id"),
        created_at=_as_utc(conv.created_at),
        updated_at=_as_utc(conv.updated_at),
    )


def list_user_conversations(db: Session, user: User) -> list[ConversationSummaryOut]:
    """Return all conversations owned by ``user``, most recently updated first."""
    stmt = (
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
    )
    return [_to_summary(c) for c in db.scalars(stmt).all()]


def get_user_conversation_detail(
    db: Session,
    user: User,
    conversation_id: str,
) -> ConversationDetailOut:
    """Return full message history and state summary for an owned conversation."""
    stmt = (
        select(Conversation)
        .where(Conversation.id == conversation_id, Conversation.user_id == user.id)
        .options(selectinload(Conversation.messages))
    )
    conv = db.scalars(stmt).first()
    if conv is None:
        raise ConversationNotFoundError("Conversation not found.")

    state: dict[str, Any] = conv.state_json or {}
    summary = _to_summary(conv)
    return ConversationDetailOut(
        **summary.model_dump(),
        session_constraints=state.get("session_constraints") or {},
        selected_restaurant=state.get("selected_restaurant"),
        selected_dishes=state.get("selected_dishes") or [],
        cart_summary=state.get("cart_summary"),
        pending_high_value_confirmation=bool(
            state.get("pending_high_value_confirmation", False)
        ),
        messages=[
            ChatMessageOut(
                id=msg.id,
                role=msg.role,
                content=msg.content,
                tool_trace=list(msg.tool_trace_json)
                if isinstance(msg.tool_trace_json, list)
                else [],
                created_at=_as_utc(msg.created_at),
            )
            for msg in conv.messages
        ],
    )
