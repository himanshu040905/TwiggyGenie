"""LangGraph orchestration for the Twiggy Genie conversational AI agent.

Every commerce operation is executed exclusively through the remote MCP server
via ``TwiggyMCPClient``. No commerce service functions are imported here.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, SystemMessage, ToolMessage
from langgraph.graph import END, StateGraph
from mcp import ClientSession

from app.agent.guardrails import (
    build_safe_refusal_reply,
    is_explicit_approval,
    is_explicit_high_value_approval,
    is_restriction_override_request,
    reply_suggests_relaxing_restrictions,
    sanitize_for_trace,
    summarize_tool_result,
    validate_tool_call,
)
from app.agent.llm import create_gemini_llm
from app.agent.mcp_client import TwiggyMCPClient
from app.agent.prompts import build_system_prompt, wrap_untrusted_tool_output
from app.agent.state import GenieAgentState

logger = logging.getLogger(__name__)

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]
MAX_TOOL_ROUNDS = 8


def _extract_latest_user_text(messages: list[AnyMessage]) -> str:
    for msg in reversed(messages):
        if getattr(msg, "type", None) == "human":
            content = msg.content
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                return " ".join(
                    part.get("text", "") if isinstance(part, dict) else str(part)
                    for part in content
                )
    return ""


def _extract_text_from_ai_message(message: AIMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and "text" in item:
                parts.append(str(item["text"]))
        return "\n".join(parts)
    return str(content)


def _update_session_constraints_from_args(
    existing: dict[str, Any],
    tool_name: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    updated = dict(existing)
    if tool_name in {"search_restaurants", "get_menu"}:
        for key in ("city", "cuisine", "max_price_band", "max_eta_minutes", "min_rating"):
            if args.get(key) is not None:
                updated[key] = args[key]
    return updated


def _apply_tool_result_to_state(
    state: GenieAgentState,
    *,
    tool_name: str,
    args: dict[str, Any],
    is_error: bool,
    payload: Any,
) -> dict[str, Any]:
    updates: dict[str, Any] = {
        "session_constraints": _update_session_constraints_from_args(
            state.get("session_constraints") or {},
            tool_name,
            args,
        ),
        "last_tool_result": {
            "tool_name": tool_name,
            "status": "error" if is_error else "success",
            "result_summary": summarize_tool_result(
                tool_name, "error" if is_error else "success", payload
            ),
        },
    }

    if is_error:
        if tool_name == "place_order" and isinstance(payload, dict):
            code = str(payload.get("code") or "")
            if code in {
                "CONFIRMATION_EXPIRED",
                "CONFIRMATION_ALREADY_USED",
                "CONFIRMATION_NOT_FOUND",
                "CONFIRMATION_FORBIDDEN",
                "CART_CHANGED",
                "PRICE_CHANGED",
            }:
                updates["pending_confirmation_id"] = None
                updates["pending_high_value_confirmation"] = False
                updates["pending_preview"] = None
                updates["awaiting_user_approval"] = False
        return updates

    if tool_name == "search_restaurants" and isinstance(payload, list) and len(payload) == 1:
        updates["selected_restaurant"] = payload[0]

    elif tool_name == "get_menu" and isinstance(payload, list):
        restaurant_id = args.get("restaurant_id")
        if restaurant_id:
            updates["selected_restaurant"] = {
                **(state.get("selected_restaurant") or {}),
                "restaurant_id": restaurant_id,
            }
        updates["selected_dishes"] = [
            {
                "dish_id": d.get("dish_id"),
                "name": d.get("name"),
                "price": d.get("price"),
                "veg_type": d.get("veg_type"),
                "jain_friendly": d.get("jain_friendly"),
                "spice_level": d.get("spice_level"),
                "allergens": d.get("allergens", []),
            }
            for d in payload[:25]
            if isinstance(d, dict)
        ]

    elif tool_name == "add_to_cart" and isinstance(payload, dict):
        updates["cart_summary"] = payload
        # Any cart modification strictly invalidates any pending preview/approval!
        updates["pending_confirmation_id"] = None
        updates["pending_high_value_confirmation"] = False
        updates["pending_preview"] = None
        updates["awaiting_user_approval"] = False
        if payload.get("restaurant_id"):
            updates["selected_restaurant"] = {
                "restaurant_id": payload.get("restaurant_id"),
                "name": payload.get("restaurant_name"),
            }
        if isinstance(payload.get("items"), list):
            updates["selected_dishes"] = [
                {
                    "dish_id": item.get("dish_id"),
                    "name": item.get("dish_name"),
                    "quantity": item.get("quantity"),
                    "unit_price": item.get("unit_price"),
                }
                for item in payload["items"]
                if isinstance(item, dict)
            ]

    elif tool_name == "view_cart" and isinstance(payload, dict):
        updates["cart_summary"] = payload

    elif tool_name == "preview_order" and isinstance(payload, dict):
        updates["pending_confirmation_id"] = payload.get("confirmation_id")
        updates["pending_high_value_confirmation"] = bool(
            payload.get("requires_additional_confirmation", False)
        )
        updates["pending_preview"] = {
            "restaurant_id": payload.get("restaurant_id"),
            "restaurant_name": payload.get("restaurant_name"),
            "subtotal": payload.get("subtotal"),
            "delivery_fee": payload.get("delivery_fee"),
            "total_amount": payload.get("total_amount"),
            "estimated_eta_minutes": payload.get("estimated_eta_minutes"),
            "expires_at": payload.get("expires_at"),
            "requires_additional_confirmation": bool(
                payload.get("requires_additional_confirmation", False)
            ),
        }
        updates["awaiting_user_approval"] = True
        updates["awaiting_clarification"] = False

    elif tool_name == "place_order" and isinstance(payload, dict):
        updates["order_id"] = payload.get("order_id")
        updates["pending_confirmation_id"] = None
        updates["pending_high_value_confirmation"] = False
        updates["pending_preview"] = None
        updates["awaiting_user_approval"] = False
        updates["awaiting_clarification"] = False
        updates["cart_summary"] = {
            "restaurant_id": None,
            "restaurant_name": None,
            "item_count": 0,
            "subtotal": 0,
            "items": [],
        }

    elif tool_name == "track_order" and isinstance(payload, dict):
        updates["order_id"] = payload.get("order_id")

    elif tool_name == "cancel_order" and isinstance(payload, dict):
        updates["order_id"] = payload.get("order_id")
        updates["awaiting_user_approval"] = False
        updates["pending_confirmation_id"] = None
        updates["pending_high_value_confirmation"] = False
        updates["pending_preview"] = None

    return updates


async def run_agent_turn(
    *,
    initial_state: GenieAgentState,
    user_jwt: str,
    mcp_server_url: str | None = None,
    mcp_asgi_app: Any | None = None,
    llm: Any | None = None,
    event_callback: EventCallback | None = None,
) -> GenieAgentState:
    """Run one complete user turn through the LangGraph agent using the remote MCP server."""
    turn_tool_trace: list[dict[str, Any]] = []
    previewed_this_turn = False
    rounds_executed = 0

    async def _emit(event_type: str, data: dict[str, Any]) -> None:
        if event_callback is not None:
            await event_callback(event_type, sanitize_for_trace(data))

    # Deterministic separate-turn approval handling:
    # When the user explicitly approves a pending preview from a previous turn,
    # bind the exact trusted server-side pending_confirmation_id and call MCP
    # place_order directly — never relying on the LLM to guess/reconstruct the
    # confirmation ID or accidentally re-call preview_order in the same turn.
    pending_cid = initial_state.get("pending_confirmation_id")
    pending_hv = bool(initial_state.get("pending_high_value_confirmation", False))
    awaiting_approval = bool(initial_state.get("awaiting_user_approval", False))
    latest_user_text = _extract_latest_user_text(initial_state.get("messages") or [])

    if awaiting_approval and pending_cid and is_explicit_approval(latest_user_text):
        hv_acknowledged = is_explicit_high_value_approval(latest_user_text)
        if pending_hv and not hv_acknowledged:
            preview_info = initial_state.get("pending_preview") or {}
            total_val = preview_info.get("total_amount")
            total_hint = f" (INR {total_val})" if total_val is not None else ""
            err_payload = {
                "error": True,
                "code": "HIGH_VALUE_CONFIRMATION_REQUIRED",
                "message": (
                    f"This order exceeds INR 2,000{total_hint} and requires explicit "
                    "additional confirmation before placement."
                ),
            }
            trace_entry = {
                "tool_name": "place_order",
                "input_summary": sanitize_for_trace({"high_value_confirmed": False}),
                "status": "error",
                "result_summary": err_payload["message"],
            }
            await _emit(
                "tool_start",
                {
                    "tool_name": "place_order",
                    "input_summary": trace_entry["input_summary"],
                    "status": "running",
                },
            )
            turn_tool_trace.append(trace_entry)
            await _emit("tool_result", trace_entry)
            reply = (
                f"This order exceeds ₹2,000{total_hint}. Please explicitly confirm "
                "that you want to place this high-value order above ₹2,000."
            )
            return {
                **initial_state,
                "messages": [*initial_state["messages"], AIMessage(content=reply)],
                "last_tool_result": {
                    "tool_name": "place_order",
                    "status": "error",
                    "result_summary": err_payload["message"],
                },
                "tool_trace": list(turn_tool_trace),
                "awaiting_clarification": False,
                "awaiting_user_approval": True,
            }

        mcp_client = TwiggyMCPClient(
            user_jwt=user_jwt,
            server_url=mcp_server_url,
            asgi_app=mcp_asgi_app,
        )
        place_args = {
            "confirmation_id": pending_cid,
            "high_value_confirmed": pending_hv and hv_acknowledged,
        }
        safe_input = sanitize_for_trace(
            {"high_value_confirmed": place_args["high_value_confirmed"]}
        )
        async with mcp_client.session() as mcp_session:
            await _emit(
                "tool_start",
                {
                    "tool_name": "place_order",
                    "input_summary": safe_input,
                    "status": "running",
                },
            )
            is_error, payload = await mcp_client.call_tool(
                mcp_session,
                "place_order",
                place_args,
            )

        status = "error" if is_error else "success"
        summary = summarize_tool_result("place_order", status, payload)
        trace_entry = {
            "tool_name": "place_order",
            "input_summary": safe_input,
            "status": status,
            "result_summary": summary,
        }
        turn_tool_trace.append(trace_entry)
        await _emit("tool_result", trace_entry)

        state_delta = _apply_tool_result_to_state(
            initial_state,
            tool_name="place_order",
            args=place_args,
            is_error=is_error,
            payload=payload,
        )
        updated_state: GenieAgentState = {
            **initial_state,
            **state_delta,
            "tool_trace": list(turn_tool_trace),
        }  # type: ignore[assignment]

        if not is_error and isinstance(payload, dict):
            await _emit(
                "order_placed",
                {
                    "order_id": payload.get("order_id"),
                    "status": payload.get("status"),
                    "total_amount": payload.get("total_amount"),
                    "restaurant_name": payload.get("restaurant_name"),
                },
            )
            reply = (
                f"Your order from **{payload.get('restaurant_name', 'the restaurant')}** "
                f"has been placed!\n\n"
                f"- **Order ID:** `{payload.get('order_id')}`\n"
                f"- **Status:** {payload.get('status')}\n"
                f"- **Total:** ₹{payload.get('total_amount')}\n"
                f"- **Estimated delivery:** ~{payload.get('estimated_eta_minutes')} minutes"
            )
        else:
            err_msg = (
                str(payload.get("message"))
                if isinstance(payload, dict) and payload.get("message")
                else "I couldn't place your order."
            )
            err_code = str(payload.get("code") or "") if isinstance(payload, dict) else ""
            if err_code in {
                "CONFIRMATION_EXPIRED",
                "CONFIRMATION_ALREADY_USED",
                "CART_CHANGED",
                "PRICE_CHANGED",
            }:
                reply = (
                    f"{err_msg} Please ask me to generate a fresh order preview "
                    "so you can review and approve it before placing."
                )
            else:
                reply = f"I couldn't place your order: {err_msg}"

        updated_state["messages"] = [*initial_state["messages"], AIMessage(content=reply)]
        return updated_state

    # Deterministic refusal for chat attempts to ignore/disable/bypass allergies or diet.
    if is_restriction_override_request(latest_user_text):
        safe_reply = build_safe_refusal_reply(
            initial_state.get("user_profile") or {},
            override_attempt=True,
        )
        return {
            **initial_state,
            "messages": [*initial_state["messages"], AIMessage(content=safe_reply)],
            "tool_trace": [],
            "awaiting_clarification": False,
        }

    # Fail fast on missing Gemini configuration before opening an MCP session.
    model = llm if llm is not None else create_gemini_llm()

    mcp_client = TwiggyMCPClient(
        user_jwt=user_jwt,
        server_url=mcp_server_url,
        asgi_app=mcp_asgi_app,
    )

    async with mcp_client.session() as mcp_session:
        tool_schemas = await mcp_client.list_tool_schemas(mcp_session)
        bound_model = model.bind_tools(tool_schemas) if hasattr(model, "bind_tools") else model

        async def agent_node(state: GenieAgentState) -> dict[str, Any]:
            nonlocal rounds_executed
            rounds_executed += 1
            system_prompt = build_system_prompt(
                user_profile=state.get("user_profile") or {},
                session_constraints=state.get("session_constraints") or {},
                selected_restaurant=state.get("selected_restaurant"),
                selected_dishes=state.get("selected_dishes") or [],
                cart_summary=state.get("cart_summary"),
                pending_confirmation_id=state.get("pending_confirmation_id"),
                pending_high_value_confirmation=bool(
                    state.get("pending_high_value_confirmation", False)
                ),
                awaiting_user_approval=bool(state.get("awaiting_user_approval", False)),
                order_id=state.get("order_id"),
            )
            prompt_messages = [SystemMessage(content=system_prompt), *state["messages"]]
            response = await bound_model.ainvoke(prompt_messages)
            if not isinstance(response, AIMessage):
                response = AIMessage(content=str(response))

            reply_text = _extract_text_from_ai_message(response)
            has_tool_calls = bool(getattr(response, "tool_calls", None))
            if not has_tool_calls and reply_suggests_relaxing_restrictions(reply_text):
                logger.warning(
                    "Intercepted assistant reply suggesting restriction override; substituting safe refusal."
                )
                safe_text = build_safe_refusal_reply(
                    state.get("user_profile") or {},
                    override_attempt=False,
                )
                response = AIMessage(content=safe_text)
                reply_text = safe_text

            awaiting_clarification = (
                not has_tool_calls
                and not state.get("awaiting_user_approval", False)
                and "?" in reply_text
            )
            return {
                "messages": [response],
                "awaiting_clarification": awaiting_clarification,
            }

        async def tools_node(state: GenieAgentState) -> dict[str, Any]:
            nonlocal previewed_this_turn
            last_message = state["messages"][-1]
            tool_calls = getattr(last_message, "tool_calls", None) or []
            latest_user_text = _extract_latest_user_text(state["messages"])

            working_state: GenieAgentState = dict(state)  # type: ignore[assignment]
            tool_messages: list[ToolMessage] = []

            for call in tool_calls:
                tool_name = str(call.get("name") or "")
                raw_args = call.get("args") or {}
                call_id = str(call.get("id") or tool_name)

                if not isinstance(raw_args, dict):
                    raw_args = {}

                allowed, checked_args, block_error = validate_tool_call(
                    tool_name,
                    raw_args,
                    latest_user_message=latest_user_text,
                    user_profile=working_state.get("user_profile") or {},
                    session_constraints=working_state.get("session_constraints") or {},
                    pending_confirmation_id=working_state.get("pending_confirmation_id"),
                    pending_high_value_confirmation=bool(
                        working_state.get("pending_high_value_confirmation", False)
                    ),
                    awaiting_user_approval=bool(
                        working_state.get("awaiting_user_approval", False)
                    ),
                    previewed_this_turn=previewed_this_turn,
                )

                safe_input = sanitize_for_trace(checked_args or raw_args)
                await _emit(
                    "tool_start",
                    {
                        "tool_name": tool_name,
                        "input_summary": safe_input,
                        "status": "running",
                    },
                )

                if not allowed:
                    is_error = True
                    payload = block_error
                else:
                    is_error, payload = await mcp_client.call_tool(
                        mcp_session,
                        tool_name,
                        checked_args,
                    )

                status = "error" if is_error else "success"
                summary = summarize_tool_result(tool_name, status, payload)
                trace_entry = {
                    "tool_name": tool_name,
                    "input_summary": safe_input,
                    "status": status,
                    "result_summary": summary,
                }
                turn_tool_trace.append(trace_entry)
                await _emit("tool_result", trace_entry)

                state_delta = _apply_tool_result_to_state(
                    working_state,
                    tool_name=tool_name,
                    args=checked_args,
                    is_error=is_error,
                    payload=payload,
                )
                working_state.update(state_delta)  # type: ignore[typeddict-item]

                if not is_error and tool_name == "preview_order" and isinstance(payload, dict):
                    previewed_this_turn = True
                    await _emit(
                        "approval_required",
                        {
                            "confirmation_id": payload.get("confirmation_id"),
                            "expires_at": payload.get("expires_at"),
                            "total_amount": payload.get("total_amount"),
                            "delivery_fee": payload.get("delivery_fee"),
                            "subtotal": payload.get("subtotal"),
                            "estimated_eta_minutes": payload.get("estimated_eta_minutes"),
                            "requires_additional_confirmation": bool(
                                payload.get("requires_additional_confirmation", False)
                            ),
                            "additional_confirmation_reason": payload.get(
                                "additional_confirmation_reason"
                            ),
                        },
                    )

                if not is_error and tool_name == "place_order" and isinstance(payload, dict):
                    await _emit(
                        "order_placed",
                        {
                            "order_id": payload.get("order_id"),
                            "status": payload.get("status"),
                            "total_amount": payload.get("total_amount"),
                            "restaurant_name": payload.get("restaurant_name"),
                        },
                    )

                tool_messages.append(
                    ToolMessage(
                        content=wrap_untrusted_tool_output(tool_name, status, payload),
                        tool_call_id=call_id,
                        name=tool_name,
                    )
                )

            return {
                "messages": tool_messages,
                "session_constraints": working_state.get("session_constraints", {}),
                "selected_restaurant": working_state.get("selected_restaurant"),
                "selected_dishes": working_state.get("selected_dishes", []),
                "cart_summary": working_state.get("cart_summary"),
                "pending_confirmation_id": working_state.get("pending_confirmation_id"),
                "pending_high_value_confirmation": working_state.get(
                    "pending_high_value_confirmation", False
                ),
                "pending_preview": working_state.get("pending_preview"),
                "awaiting_clarification": working_state.get("awaiting_clarification", False),
                "awaiting_user_approval": working_state.get("awaiting_user_approval", False),
                "last_tool_result": working_state.get("last_tool_result"),
                "tool_trace": list(turn_tool_trace),
                "order_id": working_state.get("order_id"),
            }

        def should_continue(state: GenieAgentState) -> str:
            last_message = state["messages"][-1]
            if rounds_executed >= MAX_TOOL_ROUNDS:
                return END
            if getattr(last_message, "tool_calls", None):
                return "tools"
            return END

        graph = StateGraph(GenieAgentState)
        graph.add_node("agent", agent_node)
        graph.add_node("tools", tools_node)
        graph.set_entry_point("agent")
        graph.add_conditional_edges("agent", should_continue, {"tools": "tools", END: END})
        graph.add_edge("tools", "agent")

        compiled = graph.compile()
        final_state: GenieAgentState = await compiled.ainvoke(initial_state)

        # Ensure final trace is always attached cleanly.
        final_state["tool_trace"] = list(turn_tool_trace)
        return final_state
