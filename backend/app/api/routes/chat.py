"""Authenticated Genie chat SSE and conversation history endpoints."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from langchain_core.messages import AIMessage
from sqlalchemy.orm import Session

from app.agent.graph import _extract_text_from_ai_message, run_agent_turn
from app.agent.guardrails import sanitize_for_trace
from app.agent.llm import LLMConfigurationError
from app.core.database import get_db
from app.core.security import bearer_scheme, get_current_user
from app.models.user import User
from app.schemas.chat import (
    ChatRequest,
    ConversationDetailOut,
    ConversationSummaryOut,
)
from app.services import conversations as conv_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _format_sse(event: str, data: dict[str, Any]) -> str:
    safe = sanitize_for_trace(data)
    return f"event: {event}\ndata: {json.dumps(safe, ensure_ascii=False)}\n\n"


@router.post("")
async def chat_with_genie(
    payload: ChatRequest,
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Run one authenticated Genie conversation turn and stream SSE events."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_jwt = credentials.credentials

    try:
        conversation = conv_service.get_or_create_conversation(
            db,
            current_user,
            conversation_id=payload.conversation_id,
            first_message=payload.message,
        )
    except conv_service.ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc

    initial_state = conv_service.build_initial_agent_state(
        conversation,
        current_user,
        payload.message,
    )
    conversation_id = conversation.id
    llm_override = getattr(request.app.state, "agent_llm_override", None)
    mcp_asgi_app = getattr(request.app.state, "mcp_asgi_app", None)

    async def event_stream() -> AsyncIterator[str]:
        queue: asyncio.Queue[tuple[str, dict[str, Any]] | None] = asyncio.Queue()

        async def emit(event_type: str, data: dict[str, Any]) -> None:
            await queue.put((event_type, data))

        async def runner() -> None:
            try:
                final_state = await run_agent_turn(
                    initial_state=initial_state,
                    user_jwt=user_jwt,
                    mcp_asgi_app=mcp_asgi_app,
                    llm=llm_override,
                    event_callback=emit,
                )

                # Extract final assistant text reply.
                reply_text = ""
                for msg in reversed(final_state.get("messages", [])):
                    if isinstance(msg, AIMessage):
                        reply_text = _extract_text_from_ai_message(msg).strip()
                        break

                conv_service.save_turn(
                    db,
                    conversation,
                    user_message=payload.message,
                    assistant_reply=reply_text,
                    final_state=final_state,
                )

                if final_state.get("awaiting_clarification"):
                    await queue.put(
                        (
                            "clarification",
                            {
                                "conversation_id": conversation_id,
                                "question": reply_text,
                            },
                        )
                    )

                if reply_text:
                    await queue.put(("token", {"content": reply_text}))

                await queue.put(
                    (
                        "done",
                        {
                            "conversation_id": conversation_id,
                            "status": "ok",
                            "awaiting_clarification": bool(
                                final_state.get("awaiting_clarification", False)
                            ),
                            "awaiting_user_approval": bool(
                                final_state.get("awaiting_user_approval", False)
                            ),
                            "pending_confirmation_id": final_state.get(
                                "pending_confirmation_id"
                            ),
                            "pending_high_value_confirmation": bool(
                                final_state.get("pending_high_value_confirmation", False)
                            ),
                            "order_id": final_state.get("order_id"),
                            "tool_trace": final_state.get("tool_trace", []),
                        },
                    )
                )
            except LLMConfigurationError as exc:
                await queue.put(
                    (
                        "error",
                        {
                            "code": "LLM_CONFIGURATION_ERROR",
                            "message": str(exc),
                        },
                    )
                )
                await queue.put(
                    (
                        "done",
                        {
                            "conversation_id": conversation_id,
                            "status": "error",
                        },
                    )
                )
            except Exception:
                logger.exception("Unhandled error during Genie chat turn.")
                await queue.put(
                    (
                        "error",
                        {
                            "code": "AGENT_EXECUTION_ERROR",
                            "message": "An unexpected error occurred while processing your request.",
                        },
                    )
                )
                await queue.put(
                    (
                        "done",
                        {
                            "conversation_id": conversation_id,
                            "status": "error",
                        },
                    )
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(runner())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                event_type, data = item
                yield _format_sse(event_type, data)
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        },
    )


@router.get("/sessions", response_model=list[ConversationSummaryOut])
def list_chat_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ConversationSummaryOut]:
    """List conversation sessions belonging to the authenticated user."""
    return conv_service.list_user_conversations(db, current_user)


@router.get("/sessions/{conversation_id}", response_model=ConversationDetailOut)
def get_chat_session(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailOut:
    """Return history and non-secret state summary for an owned conversation."""
    try:
        return conv_service.get_user_conversation_detail(db, current_user, conversation_id)
    except conv_service.ConversationNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        ) from exc
