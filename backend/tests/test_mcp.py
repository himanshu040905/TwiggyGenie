"""End-to-end MCP Streamable HTTP protocol tests using the official MCP SDK client."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Generator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.database import create_db_engine, get_db, init_db
from app.core.security import create_access_token
from app.main import create_app
from app.models.dish import Dish
from app.models.order import Order
from app.models.restaurant import Restaurant
from app.services import order_simulator
from app.services.data_importer import import_dataset

TEST_JWT_SECRET = "test-secret-key-for-mcp-tests-at-least-32-chars!"
EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}


@pytest.fixture()
def mcp_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[Any, sessionmaker[Session], TestClient], None, None]:
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("ENABLE_ORDER_SIMULATOR", "true")
    monkeypatch.setenv("DELIVERY_FEE_INR", "40")
    monkeypatch.setenv("FREE_DELIVERY_MIN_INR", "500")
    monkeypatch.setenv("HIGH_VALUE_ORDER_THRESHOLD_INR", "2000")
    get_settings.cache_clear()

    db_path = tmp_path / "test_mcp.db"
    test_engine = create_db_engine(f"sqlite:///{db_path}")
    init_db(test_engine)
    testing_session_local = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=test_engine,
        class_=Session,
    )

    settings = get_settings()
    with testing_session_local() as session:
        import_dataset(
            session,
            settings.restaurants_path,
            settings.dishes_path,
            strict=True,
        )

    def _override_get_db() -> Generator[Session, None, None]:
        db = testing_session_local()
        try:
            yield db
        finally:
            db.close()

    app = create_app(mcp_session_factory=testing_session_local)
    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as client:
        yield app, testing_session_local, client

    app.dependency_overrides.clear()
    test_engine.dispose()
    get_settings.cache_clear()


def _create_user_and_token(
    client: TestClient,
    *,
    email: str,
    dietary_preference: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
) -> tuple[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "StrongPassword123!",
            "city": city,
            "delivery_address": "10 Church Street, Bengaluru",
            "dietary_preference": dietary_preference,
            "allergens": [] if allergens is None else allergens,
            "default_budget_inr": 800,
        },
    )
    assert reg.status_code == 201
    user_id = reg.json()["id"]

    login = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPassword123!"},
    )
    assert login.status_code == 200
    return user_id, login.json()["access_token"]


@asynccontextmanager
async def _mcp_session(app: Any, token: str) -> AsyncIterator[ClientSession]:
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(
        transport=transport,
        base_url="http://127.0.0.1:8000",
        headers={"Authorization": f"Bearer {token}"},
    ) as http_client:
        async with streamable_http_client(
            "http://127.0.0.1:8000/mcp",
            http_client=http_client,
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                yield session


def _extract_json(result: Any) -> Any:
    """Parse tool text content into JSON (list or dict)."""
    assert result.content, "Expected non-empty MCP tool content"
    texts = [block.text for block in result.content if hasattr(block, "text")]
    if len(texts) == 1:
        return json.loads(texts[0])
    # MCP SDK serializes list returns as multiple TextContent blocks (one per item).
    return [json.loads(t) for t in texts]


def _extract_error(result: Any) -> dict[str, Any]:
    assert result.is_error, f"Expected MCP error result, got success: {result.content}"
    raw_text = result.content[0].text
    # MCP SDK v2 wraps ToolError text as "Error executing tool <name>: <payload>".
    json_start = raw_text.find("{")
    assert json_start != -1, f"Expected JSON error payload in: {raw_text!r}"
    parsed = json.loads(raw_text[json_start:])
    assert parsed["error"] is True
    return parsed


def test_mcp_auth_rejects_missing_invalid_and_expired_tokens(
    mcp_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, _, client = mcp_env
    user_id, _ = _create_user_and_token(client, email="authcheck@example.com")
    expired_token, _ = create_access_token(
        subject=user_id,
        expires_delta=timedelta(seconds=-10),
    )

    async def _run() -> None:
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(
            transport=transport,
            base_url="http://127.0.0.1:8000",
        ) as http_client:
            init_payload = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0"},
                },
            }
            # Missing bearer token
            r_missing = await http_client.post("/mcp", json=init_payload)
            assert r_missing.status_code == 401

            # Invalid bearer token
            r_invalid = await http_client.post(
                "/mcp",
                json=init_payload,
                headers={"Authorization": "Bearer not-a-valid-token"},
            )
            assert r_invalid.status_code == 401

            # Expired bearer token
            r_expired = await http_client.post(
                "/mcp",
                json=init_payload,
                headers={"Authorization": f"Bearer {expired_token}"},
            )
            assert r_expired.status_code == 401

    asyncio.run(_run())


def test_mcp_initialize_and_tool_discovery_schema(
    mcp_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, _, client = mcp_env
    _, token = _create_user_and_token(client, email="discover@example.com")

    async def _run() -> None:
        async with _mcp_session(app, token) as session:
            init_result = await session.initialize()
            assert init_result.server_info.name == "Twiggy Genie MCP"

            tools_result = await session.list_tools()
            tool_map = {tool.name: tool for tool in tools_result.tools}
            assert set(tool_map.keys()) == EXPECTED_TOOLS
            assert len(tool_map) == 8

            # Verify no tool accepts user_id or client-supplied prices/totals.
            for tool_name, tool in tool_map.items():
                props = tool.input_schema.get("properties", {})
                assert "user_id" not in props, f"{tool_name} must not expose user_id"
                assert "price" not in props, f"{tool_name} must not expose price"
                assert "total" not in props, f"{tool_name} must not expose total"
                assert "total_amount" not in props, f"{tool_name} must not expose total_amount"
                assert tool.description

            # Required parameters checks
            assert tool_map["get_menu"].input_schema.get("required") == ["restaurant_id"]
            assert set(tool_map["add_to_cart"].input_schema.get("required", [])) == {
                "dish_id",
                "quantity",
            }
            assert tool_map["place_order"].input_schema.get("required") == ["confirmation_id"]
            assert tool_map["track_order"].input_schema.get("required") == ["order_id"]
            assert tool_map["cancel_order"].input_schema.get("required") == ["order_id"]

    asyncio.run(_run())


def test_mcp_discovery_dietary_allergen_and_closed_restaurant_rules(
    mcp_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = mcp_env
    _, jain_token = _create_user_and_token(
        client,
        email="jain.mcp@example.com",
        dietary_preference="jain",
        allergens=["gluten"],
    )

    with session_factory() as session:
        closed_r = session.scalars(
            select(Restaurant).where(Restaurant.is_open.is_(False))
        ).first()
        assert closed_r is not None
        closed_dish = session.scalars(
            select(Dish).where(Dish.restaurant_id == closed_r.id)
        ).first()
        assert closed_dish is not None
        closed_dish_id = closed_dish.id

    async def _run() -> None:
        async with _mcp_session(app, jain_token) as session:
            await session.initialize()

            # search_restaurants works with dietary/allergen filters
            res = await session.call_tool(
                "search_restaurants",
                {
                    "city": "Bengaluru",
                    "dietary_preference": "jain",
                    "exclude_allergens": ["gluten"],
                },
            )
            assert not res.is_error
            restaurants = _extract_json(res)
            assert len(restaurants) > 0
            assert all(r["city"] == "Bengaluru" for r in restaurants)
            assert all("estimated_eta_minutes" in r for r in restaurants)

            # get_menu filters Jain + gluten exclusion and exposes allergen_metadata_complete
            menu_res = await session.call_tool(
                "get_menu",
                {
                    "restaurant_id": "R001",
                    "dietary_preference": "jain",
                    "exclude_allergens": ["gluten"],
                },
            )
            assert not menu_res.is_error
            dishes = _extract_json(menu_res)
            assert len(dishes) > 0
            assert all(d["jain_friendly"] is True and d["veg_type"] == "veg" for d in dishes)
            assert all("gluten" not in d["allergens"] for d in dishes)
            assert all(d["allergen_metadata_complete"] is True for d in dishes)
            assert all(d["dish_id"] not in {"D0001", "D0003"} for d in dishes)

            # add_to_cart rejects non-Jain veg dish D0001
            bad_diet = await session.call_tool(
                "add_to_cart",
                {"dish_id": "D0001", "quantity": 1},
            )
            assert _extract_error(bad_diet)["code"] == "SAFETY_POLICY_VIOLATION"

            # add_to_cart rejects gluten dish D0003
            bad_allergen = await session.call_tool(
                "add_to_cart",
                {"dish_id": "D0003", "quantity": 1},
            )
            assert _extract_error(bad_allergen)["code"] == "SAFETY_POLICY_VIOLATION"

            # add_to_cart rejects closed restaurant dish
            closed_err = await session.call_tool(
                "add_to_cart",
                {"dish_id": closed_dish_id, "quantity": 1},
            )
            assert _extract_error(closed_err)["code"] == "RESTAURANT_CLOSED"

            # Unknown restaurant in get_menu
            missing_r = await session.call_tool(
                "get_menu",
                {"restaurant_id": "R999"},
            )
            assert _extract_error(missing_r)["code"] == "RESTAURANT_NOT_FOUND"

    asyncio.run(_run())


def test_mcp_full_order_flow_replay_high_value_isolation_and_cancel(
    mcp_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, session_factory, client = mcp_env
    _, alice_token = _create_user_and_token(client, email="alice.mcp@example.com")
    _, bob_token = _create_user_and_token(client, email="bob.mcp@example.com")

    async def _run() -> None:
        async with _mcp_session(app, alice_token) as alice, _mcp_session(app, bob_token) as bob:
            await alice.initialize()
            await bob.initialize()

            # Alice adds D0001 (343) x 7 = 2401 (> 2000 -> high value!)
            add_res = await alice.call_tool(
                "add_to_cart",
                {"dish_id": "D0001", "quantity": 7},
            )
            assert not add_res.is_error
            assert _extract_json(add_res)["subtotal"] == 2401

            # Bob's cart must remain completely isolated & empty
            bob_cart = _extract_json(await bob.call_tool("view_cart", {}))
            assert bob_cart["items"] == []
            assert bob_cart["subtotal"] == 0

            # Preview order returns confirmation_id & flags high-value order
            preview_res = await alice.call_tool("preview_order", {})
            assert not preview_res.is_error
            preview = _extract_json(preview_res)
            cid = preview["confirmation_id"]
            assert preview["requires_additional_confirmation"] is True
            assert preview["total_amount"] > 2000

            # Invalid confirmation ID rejected
            invalid_place = await alice.call_tool(
                "place_order",
                {"confirmation_id": "invalid-confirmation-id-000000"},
            )
            assert _extract_error(invalid_place)["code"] == "CONFIRMATION_NOT_FOUND"

            # High-value placement without additional confirmation rejected
            blocked_hv = await alice.call_tool(
                "place_order",
                {"confirmation_id": cid, "high_value_confirmed": False},
            )
            assert _extract_error(blocked_hv)["code"] == "ADDITIONAL_CONFIRMATION_REQUIRED"

            # Placement with high_value_confirmed=True succeeds
            placed_res = await alice.call_tool(
                "place_order",
                {"confirmation_id": cid, "high_value_confirmed": True},
            )
            assert not placed_res.is_error
            placed = _extract_json(placed_res)
            order_id = placed["order_id"]
            assert placed["status"] == "PLACED"

            # Replaying the same confirmation_id is rejected
            replay_res = await alice.call_tool(
                "place_order",
                {"confirmation_id": cid, "high_value_confirmed": True},
            )
            assert _extract_error(replay_res)["code"] == "CONFIRMATION_ALREADY_USED"

            # Bob cannot track or cancel Alice's order
            bob_track = await bob.call_tool("track_order", {"order_id": order_id})
            assert _extract_error(bob_track)["code"] == "ORDER_NOT_FOUND"
            bob_cancel = await bob.call_tool("cancel_order", {"order_id": order_id})
            assert _extract_error(bob_cancel)["code"] == "ORDER_NOT_FOUND"

            # Alice can track her order
            alice_track = _extract_json(await alice.call_tool("track_order", {"order_id": order_id}))
            assert alice_track["order_id"] == order_id
            assert alice_track["status"] == "PLACED"

            # Move Alice's order to PREPARING -> cancellation must be rejected
            with session_factory() as session:
                order_obj = session.get(Order, order_id)
                assert order_obj is not None
                order_simulator.transition_order_status(session, order_obj, "ACCEPTED")
                order_simulator.transition_order_status(session, order_obj, "PREPARING")

            late_cancel = await alice.call_tool("cancel_order", {"order_id": order_id})
            assert _extract_error(late_cancel)["code"] == "CANNOT_CANCEL_ORDER"

            # Fresh order can be cancelled while PLACED
            await alice.call_tool("add_to_cart", {"dish_id": "D0005", "quantity": 1})
            cid2 = _extract_json(await alice.call_tool("preview_order", {}))["confirmation_id"]
            order2_id = _extract_json(
                await alice.call_tool("place_order", {"confirmation_id": cid2})
            )["order_id"]
            cancelled = _extract_json(await alice.call_tool("cancel_order", {"order_id": order2_id}))
            assert cancelled["status"] == "CANCELLED"

    asyncio.run(_run())


def test_mcp_concurrent_requests_do_not_leak_user_context(
    mcp_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, _, client = mcp_env
    _, token_a = _create_user_and_token(client, email="conc.a@example.com")
    _, token_b = _create_user_and_token(client, email="conc.b@example.com")

    async def _user_workflow(token: str, dish_id: str, qty: int) -> tuple[str, int]:
        async with _mcp_session(app, token) as session:
            await session.initialize()
            await session.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": qty})
            cart = _extract_json(await session.call_tool("view_cart", {}))
            assert len(cart["items"]) == 1
            return cart["items"][0]["dish_id"], cart["items"][0]["quantity"]

    async def _run() -> None:
        # Run 6 interleaved concurrent MCP sessions across two users.
        results = await asyncio.gather(
            _user_workflow(token_a, "D0001", 1),
            _user_workflow(token_b, "D0005", 2),
            _user_workflow(token_a, "D0001", 1),
            _user_workflow(token_b, "D0005", 1),
            _user_workflow(token_a, "D0001", 1),
            _user_workflow(token_b, "D0005", 1),
        )
        for i, (dish_id, _qty) in enumerate(results):
            expected_dish = "D0001" if i % 2 == 0 else "D0005"
            assert dish_id == expected_dish

    asyncio.run(_run())


def test_mcp_tools_expose_typed_output_schemas(
    mcp_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, _, client = mcp_env
    _, token = _create_user_and_token(client, email="schemas@example.com")

    async def _run() -> None:
        async with _mcp_session(app, token) as session:
            await session.initialize()
            tools_result = await session.list_tools()
            tool_map = {tool.name: tool for tool in tools_result.tools}
            assert set(tool_map.keys()) == EXPECTED_TOOLS

            for name, tool in tool_map.items():
                schema = tool.output_schema
                assert isinstance(schema, dict), f"{name} missing output_schema"
                assert schema.get("type") == "object", f"{name} output_schema must be object"
                assert schema.get("properties"), f"{name} output_schema missing properties"

            # List-returning discovery tools wrap typed item arrays in `result`.
            rest_schema = tool_map["search_restaurants"].output_schema
            assert rest_schema is not None
            assert rest_schema["properties"]["result"]["type"] == "array"
            rest_defs = rest_schema.get("$defs", {})
            assert "MCPRestaurantResult" in rest_defs
            assert "estimated_eta_minutes" in rest_defs["MCPRestaurantResult"]["properties"]

            menu_schema = tool_map["get_menu"].output_schema
            assert menu_schema is not None
            assert menu_schema["properties"]["result"]["type"] == "array"
            menu_defs = menu_schema.get("$defs", {})
            assert "MCPDishResult" in menu_defs
            assert "allergen_metadata_complete" in menu_defs["MCPDishResult"]["properties"]

            # Object-returning cart & order tools expose their typed fields directly.
            assert "subtotal" in tool_map["view_cart"].output_schema["properties"]
            assert "subtotal" in tool_map["add_to_cart"].output_schema["properties"]
            assert "confirmation_id" in tool_map["preview_order"].output_schema["properties"]
            for order_tool in ("place_order", "track_order", "cancel_order"):
                props = tool_map[order_tool].output_schema["properties"]
                assert "order_id" in props
                assert "status" in props
                assert "events" in props

    asyncio.run(_run())


def test_mcp_discovery_enforces_authenticated_profile_defaults_and_blocks_bypass(
    mcp_env: tuple[Any, sessionmaker[Session], TestClient],
) -> None:
    app, _, client = mcp_env
    _, jain_token = _create_user_and_token(
        client,
        email="jain.default@example.com",
        dietary_preference="jain",
        allergens=["dairy"],
    )
    _, veg_token = _create_user_and_token(
        client,
        email="veg.default@example.com",
        dietary_preference="veg",
        allergens=["peanut"],
    )
    _, egg_token = _create_user_and_token(
        client,
        email="egg.default@example.com",
        dietary_preference="eggetarian",
        allergens=["shellfish"],
    )
    _, nonveg_token = _create_user_and_token(
        client,
        email="nonveg.default@example.com",
        dietary_preference="nonveg",
        allergens=[],
    )

    async def _run() -> None:
        # Jain + dairy user omitting filters AND trying to widen to nonveg
        async with _mcp_session(app, jain_token) as session:
            await session.initialize()
            default_menu = _extract_json(
                await session.call_tool("get_menu", {"restaurant_id": "R001"})
            )
            assert all(d["veg_type"] == "veg" and d["jain_friendly"] is True for d in default_menu)
            assert all("dairy" not in d["allergens"] for d in default_menu)

            # Attempting to bypass profile diet/allergens via explicit parameters fails closed
            attempt_bypass = _extract_json(
                await session.call_tool(
                    "get_menu",
                    {
                        "restaurant_id": "R001",
                        "dietary_preference": "nonveg",
                        "exclude_allergens": [],
                    },
                )
            )
            assert attempt_bypass == default_menu

        # Veg + peanut user
        async with _mcp_session(app, veg_token) as session:
            await session.initialize()
            veg_menu = _extract_json(
                await session.call_tool("get_menu", {"restaurant_id": "R001"})
            )
            assert all(d["veg_type"] == "veg" for d in veg_menu)
            assert all("peanut" not in d["allergens"] for d in veg_menu)

            # Narrowing to Jain is permitted for a veg user
            narrowed = _extract_json(
                await session.call_tool(
                    "get_menu",
                    {"restaurant_id": "R001", "dietary_preference": "jain"},
                )
            )
            assert all(d["veg_type"] == "veg" and d["jain_friendly"] is True for d in narrowed)

        # Eggetarian + shellfish user
        async with _mcp_session(app, egg_token) as session:
            await session.initialize()
            egg_menu = _extract_json(
                await session.call_tool("get_menu", {"restaurant_id": "R001"})
            )
            assert all(d["veg_type"] in {"veg", "egg"} for d in egg_menu)
            assert all("shellfish" not in d["allergens"] for d in egg_menu)

        # Nonveg user with no allergens sees full menu (and search works)
        async with _mcp_session(app, nonveg_token) as session:
            await session.initialize()
            full_menu = _extract_json(
                await session.call_tool("get_menu", {"restaurant_id": "R001"})
            )
            assert len(full_menu) == 25
            found = _extract_json(
                await session.call_tool("search_restaurants", {"city": "Bengaluru"})
            )
            assert len(found) > 0

    asyncio.run(_run())


def test_mcp_accepts_configured_public_host_and_blocks_untrusted_host(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    public_host = "api.twiggygenie.example.com"
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("MCP_RESOURCE_SERVER_URL", f"https://{public_host}/mcp")
    monkeypatch.setenv("MCP_ISSUER_URL", f"https://{public_host}")
    monkeypatch.delenv("MCP_ALLOWED_HOSTS", raising=False)
    monkeypatch.delenv("MCP_ALLOWED_ORIGINS", raising=False)
    get_settings.cache_clear()

    db_path = tmp_path / "test_mcp_public_host.db"
    test_engine = create_db_engine(f"sqlite:///{db_path}")
    init_db(test_engine)
    session_factory = sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=test_engine,
        class_=Session,
    )
    settings = get_settings()
    with session_factory() as session:
        import_dataset(session, settings.restaurants_path, settings.dishes_path, strict=True)

    def _override_get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app = create_app(mcp_session_factory=session_factory)
    app.dependency_overrides[get_db] = _override_get_db

    try:
        with TestClient(app) as client:
            token_resp = client.post(
                "/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["peanut"],
                    "city": "Bengaluru",
                    "budget": 500,
                },
            )
            assert token_resp.status_code == 200
            token = token_resp.json()["token"]

            async def _run() -> None:
                transport = httpx2.ASGITransport(app=app)
                # Configured public host succeeds via official Streamable HTTP client
                async with httpx2.AsyncClient(
                    transport=transport,
                    base_url=f"https://{public_host}",
                    headers={"Authorization": f"Bearer {token}"},
                ) as http_client:
                    async with streamable_http_client(
                        f"https://{public_host}/mcp",
                        http_client=http_client,
                    ) as (read_stream, write_stream):
                        async with ClientSession(read_stream, write_stream) as session:
                            init = await session.initialize()
                            assert init.server_info.name == "Twiggy Genie MCP"
                            tools = await session.list_tools()
                            assert len(tools.tools) == 8
                            res = await session.call_tool(
                                "search_restaurants", {"city": "Bengaluru"}
                            )
                            assert not res.is_error

                # Untrusted host is rejected by DNS rebinding protection
                async with httpx2.AsyncClient(
                    transport=transport,
                    base_url="https://evil.example.net",
                    headers={"Authorization": f"Bearer {token}"},
                ) as bad_client:
                    bad_resp = await bad_client.post(
                        "/mcp",
                        json={
                            "jsonrpc": "2.0",
                            "id": 1,
                            "method": "initialize",
                            "params": {
                                "protocolVersion": "2025-03-26",
                                "capabilities": {},
                                "clientInfo": {"name": "evil", "version": "1.0"},
                            },
                        },
                    )
                    assert bad_resp.status_code == 421

            asyncio.run(_run())
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
        get_settings.cache_clear()
