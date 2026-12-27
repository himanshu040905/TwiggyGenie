"""Pydantic v2 schemas for the Genie chat API and session history."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ChatRequest(BaseModel):
    """Input payload for POST /api/chat."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=36)

    @field_validator("message")
    @classmethod
    def validate_non_blank_message(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message must not be blank.")
        return stripped


class ToolTraceEntryOut(BaseModel):
    """Sanitized tool activity entry exposed to frontend clients."""

    tool_name: str
    input_summary: dict[str, Any]
    status: str  # "running" | "success" | "error"
    result_summary: str


class ChatMessageOut(BaseModel):
    """Persisted chat message summary."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    tool_trace: list[dict[str, Any]]
    created_at: datetime


class ConversationSummaryOut(BaseModel):
    """Summary entry returned by GET /api/chat/sessions."""

    id: str
    title: str
    awaiting_clarification: bool
    awaiting_user_approval: bool
    pending_confirmation_id: str | None
    order_id: str | None
    created_at: datetime
    updated_at: datetime


class ConversationDetailOut(ConversationSummaryOut):
    """Full conversation history and non-secret session state."""

    session_constraints: dict[str, Any]
    selected_restaurant: dict[str, Any] | None
    selected_dishes: list[dict[str, Any]]
    cart_summary: dict[str, Any] | None
    pending_high_value_confirmation: bool
    messages: list[ChatMessageOut]
