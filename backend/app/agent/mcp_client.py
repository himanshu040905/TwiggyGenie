"""Official MCP SDK Streamable HTTP client adapter for the Genie agent."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def _parse_tool_content(content_blocks: list[Any]) -> Any:
    """Parse MCP SDK v2 tool content blocks into JSON (dict, list, or text)."""
    texts = [block.text for block in content_blocks if hasattr(block, "text")]
    if not texts:
        return None
    if len(texts) == 1:
        try:
            return json.loads(texts[0])
        except json.JSONDecodeError:
            return texts[0]

    parsed_items: list[Any] = []
    for text in texts:
        try:
            parsed_items.append(json.loads(text))
        except json.JSONDecodeError:
            parsed_items.append(text)
    return parsed_items


def _parse_tool_error(content_blocks: list[Any]) -> dict[str, Any]:
    """Extract structured JSON error payload from MCP SDK v2 ToolError text."""
    raw_text = (
        content_blocks[0].text
        if content_blocks and hasattr(content_blocks[0], "text")
        else "MCP tool execution failed."
    )
    json_start = raw_text.find("{")
    if json_start != -1:
        try:
            parsed = json.loads(raw_text[json_start:])
            if isinstance(parsed, dict):
                parsed.setdefault("error", True)
                return parsed
        except json.JSONDecodeError:
            pass
    return {
        "error": True,
        "code": "MCP_TOOL_ERROR",
        "message": raw_text,
    }


def _mcp_tool_to_openai_schema(tool: Any) -> dict[str, Any]:
    """Convert an MCP Tool definition into a generic function-calling schema dict."""
    input_schema = getattr(tool, "input_schema", None) or {"type": "object", "properties": {}}
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": input_schema,
        },
    }


class TwiggyMCPClient:
    """Authenticated per-request client calling the remote ``/mcp`` endpoint."""

    def __init__(
        self,
        *,
        user_jwt: str,
        server_url: str | None = None,
        asgi_app: Any | None = None,
    ) -> None:
        if not user_jwt or not user_jwt.strip():
            raise ValueError("user_jwt is required to authenticate with MCP.")
        self._user_jwt = user_jwt.strip()
        self._server_url = (server_url or get_settings().mcp_server_url).strip()
        self._asgi_app = asgi_app

    @asynccontextmanager
    async def session(self) -> AsyncIterator[ClientSession]:
        """Open an authenticated Streamable HTTP MCP session."""
        headers = {"Authorization": f"Bearer {self._user_jwt}"}
        if self._asgi_app is not None:
            transport = httpx2.ASGITransport(app=self._asgi_app)
            async with httpx2.AsyncClient(
                transport=transport,
                base_url="http://127.0.0.1:8000",
                headers=headers,
            ) as http_client:
                async with streamable_http_client(
                    "http://127.0.0.1:8000/mcp",
                    http_client=http_client,
                ) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as mcp_session:
                        await mcp_session.initialize()
                        yield mcp_session
        else:
            async with httpx2.AsyncClient(headers=headers) as http_client:
                async with streamable_http_client(
                    self._server_url,
                    http_client=http_client,
                ) as (read_stream, write_stream):
                    async with ClientSession(read_stream, write_stream) as mcp_session:
                        await mcp_session.initialize()
                        yield mcp_session

    async def list_tool_schemas(self, mcp_session: ClientSession) -> list[dict[str, Any]]:
        """Discover the remote server's MCP tool definitions."""
        tools_result = await mcp_session.list_tools()
        return [_mcp_tool_to_openai_schema(tool) for tool in tools_result.tools]

    async def call_tool(
        self,
        mcp_session: ClientSession,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> tuple[bool, Any]:
        """Invoke a remote MCP tool and return ``(is_error, parsed_payload)``."""
        try:
            result = await mcp_session.call_tool(tool_name, arguments)
        except Exception as exc:
            logger.warning("MCP tool '%s' transport/call error: %s", tool_name, exc)
            return True, {
                "error": True,
                "code": "MCP_CALL_FAILED",
                "message": f"Failed to execute tool '{tool_name}'.",
            }

        if result.is_error:
            return True, _parse_tool_error(list(result.content))

        structured = getattr(result, "structured_content", None)
        if isinstance(structured, dict):
            if set(structured.keys()) == {"result"} and isinstance(structured["result"], list):
                return False, structured["result"]
            return False, structured

        return False, _parse_tool_content(list(result.content))
