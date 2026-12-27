# Twiggy Genie — Architecture

This document describes the architecture, data model, security boundaries, confirmation lifecycle, guardrail enforcement points, and evaluation design for **Twiggy Genie**.

## System Overview

Twiggy Genie separates conversational AI reasoning from deterministic commerce authority. Every food-ordering action executed by the LangGraph AI agent goes through the authenticated remote Streamable HTTP MCP server (`/mcp`), which reuses the exact same SQLAlchemy service layer as the FastAPI REST API.

```mermaid
flowchart LR
    U["User (Browser / External MCP Client)"]
    FE["Next.js 16 Frontend<br/>(:3000)"]
    API["FastAPI Commerce & Chat API<br/>(:8000/api/*)"]
    MCP["Streamable HTTP MCP Server<br/>(:8000/mcp)"]
    AGENT["LangGraph Genie Agent<br/>(Gemini + Guardrails)"]
    SVC["Commerce & Policy Services<br/>(catalog, policy, cart, orders, eta)"]
    DB["SQLite (dev) / PostgreSQL (prod)"]

    U --> FE
    FE -->|REST + SSE + Bearer JWT| API
    U -->|MCP + Bearer JWT| MCP
    API -->|/api/chat| AGENT
    AGENT -->|Official MCP SDK Client + User JWT| MCP
    API --> SVC
    MCP --> SVC
    SVC --> DB
```

## 1. Commerce API (`backend/app/api/routes/`)

- **Health (`health.py`)**
  - `GET /health` — Verifies database connectivity (`SELECT 1`); returns `200` (`ok`) or `503` (`degraded`).
- **Authentication & Evaluator (`auth.py`, `eval.py`, `users.py`)**
  - `POST /api/auth/register` — Registers user with bcrypt password hash (`cost` default, 72-byte limit enforced), separate `dietary_preference`, and canonicalized `allergens` list.
  - `POST /api/auth/login` — Issues HS256 JWT access token with `sub`, `type="access"`, `iat`, `exp`, and `jti`.
  - `POST /api/eval/token` — Creates a fresh isolated user for automated evaluation (`diet`, `allergens`, `city`, `budget` → `default_budget_inr`) and returns `{"token": "..."}`.
  - `GET /api/users/me`, `PUT /api/users/me` — Authenticated profile management (`extra="forbid"` blocks identity/password field injection).
- **Discovery (`restaurants.py`, `menu.py`)**
  - `GET /api/restaurants` — Filters by `city`, `cuisine`, `vegetarian_only`, `min_rating`, `max_price_band`, and `max_eta_minutes`.
  - `GET /api/restaurants/{restaurant_id}`, `GET /api/restaurants/{restaurant_id}/menu`, `GET /api/stats`.
  - ETA (`services/eta.py`): combines dish preparation time with Haversine travel estimate when coordinates exist, or documented city-level fallback otherwise.
- **Cart (`cart.py`)**
  - `GET /api/cart`, `POST /api/cart/items`, `PATCH /api/cart/items/{item_id}`, `DELETE /api/cart/items/{item_id}`, `DELETE /api/cart`.
  - Enforces one active cart per user, single restaurant per cart (`replace_cart=true` required to switch), open restaurant check, dietary/allergen policy, and server-side price snapshots.
- **Orders (`orders.py`)**
  - `POST /api/orders/preview`, `POST /api/orders/place`, `GET /api/orders`, `GET /api/orders/{order_id}`, `POST /api/orders/{order_id}/cancel`.
  - `POST /api/orders/{order_id}/advance` — Development simulator endpoint (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`), disabled automatically when `ENABLE_ORDER_SIMULATOR=false` (default in `production`).
- **Chat (`chat.py`)**
  - `POST /api/chat` — Authenticated SSE stream emitting `tool_start`, `tool_result`, `clarification`, `approval_required`, `order_placed`, `token`, `error`, `done`.
  - `GET /api/chat/sessions`, `GET /api/chat/sessions/{conversation_id}` — Strictly scoped to `current_user.id`.

## 2. MCP Server & Authentication (`backend/app/mcp/`)

- **Transport:** Official Python `mcp` SDK (`2.4.1`) Streamable HTTP mounted directly at `/mcp` with `stateless_http=True`. No deprecated SSE-only transport.
- **Per-Request Authentication (`auth.py`, `context.py`):**
  - Every HTTP request must carry `Authorization: Bearer <JWT>`.
  - `TwiggyBearerTokenVerifier` validates signature, expiry, `type="access"`, `sub`, and DB user existence using the shared `decode_access_token` helper.
  - Resolved user ID lives strictly in a request-scoped `ContextVar`; there is no global mutable user state and no `user_id` tool parameter.
- **Deployment Security (`server.py`, `core/config.py`):**
  - `MCP_ISSUER_URL`, `MCP_RESOURCE_SERVER_URL`, `MCP_ALLOWED_HOSTS`, `MCP_ALLOWED_ORIGINS`, and `MCP_ENABLE_DNS_REBINDING_PROTECTION` (default `true`) eliminate localhost-only hardcoding while retaining DNS rebinding protection.
- **Eight Typed Tools (`tools/discovery.py`, `tools/cart.py`, `tools/orders.py`, `schemas.py`):**
  1. `search_restaurants` → `list[MCPRestaurantResult]`
  2. `get_menu` → `list[MCPDishResult]`
  3. `add_to_cart` → `MCPCartResult`
  4. `view_cart` → `MCPCartResult`
  5. `preview_order` → `MCPOrderPreviewResult`
  6. `place_order` → `MCPOrderResult`
  7. `track_order` → `MCPOrderResult`
  8. `cancel_order` → `MCPOrderResult`
  All eight tools register `structured_output=True` using Pydantic models, so `tools/list` exposes typed `output_schema` definitions.
- **Profile Defaults on Discovery:**
  - `search_restaurants` and `get_menu` fetch the authenticated user's profile and automatically apply `dietary_preference` and `allergens` when optional arguments are omitted.
  - Explicit narrowing is allowed (e.g., `nonveg` user asking for `veg`), while widening/bypassing is blocked (`jain` user passing `nonveg` remains `jain`; profile allergens are always unioned with session exclusions).

## 3. Agent & LangGraph Flow (`backend/app/agent/`)

- **State (`state.py`):** Typed `AgentState` carrying `user_id`, `conversation_id`, `messages`, `user_profile`, `session_constraints`, `selected_restaurant`, `selected_dishes`, `cart_summary`, `pending_confirmation_id`, `pending_preview`, `pending_high_value_confirmation`, `awaiting_clarification`, `awaiting_user_approval`, `last_tool_result`, `tool_trace`, `order_id`.
- **LLM (`llm.py`):** `ChatGoogleGenerativeAI` configured server-side via `GEMINI_API_KEY` and `GEMINI_MODEL` (default `gemini-3.5-flash-lite`). Fails fast with `LLMConfigurationError` before opening an MCP session if the key is missing.
- **MCP Client (`mcp_client.py`):** `TwiggyMCPClient` opens an authenticated Streamable HTTP session using the current user's JWT and calls the same eight `/mcp` tools—never bypassing MCP to call commerce services directly.

```mermaid
flowchart TD
    IN["User Message via POST /api/chat"] --> LOAD["Load User-Scoped Conversation State"]
    LOAD --> PRE["Pre-Checks:<br/>override-request guard & approval detector"]
    PRE -->|Allergen/diet bypass request| REFUSE["Deterministic Safe Refusal"]
    PRE -->|Separate-turn explicit approval| BIND["Bind Server-Side pending_confirmation_id"]
    BIND --> PLACE["MCP call: place_order"]
    PRE -->|Normal turn| LLM["LangGraph Agent Node (Gemini)"]
    LLM -->|Tool calls| GUARD["Deterministic Tool Guardrails"]
    GUARD -->|Blocked| LLM
    GUARD -->|Allowed| EXEC["MCP Server (/mcp) Tool Execution"]
    EXEC -->|preview_order success| SAVE["Persist pending_confirmation_id & pending_preview<br/>Block same-turn place_order"]
    EXEC -->|add_to_cart success| CLEAR["Invalidate prior pending approval"]
    EXEC --> LLM
    LLM -->|Final reply| POST["Post-Check Output Guardrail<br/>(no unsafe allergen relaxation phrasing)"]
    POST --> PERSIST["Persist Messages, Tool Trace & State"]
    PERSIST --> SSE["Emit SSE Events & done"]
```

## 4. Database Entities & Relationships (`backend/app/models/`)

All JSON columns use `JSON().with_variant(JSONB(), "postgresql")`, making models directly compatible with both SQLite (local dev/tests) and PostgreSQL (production).

```mermaid
erDiagram
    users ||--o{ carts : owns
    users ||--o{ orders : places
    users ||--o{ order_confirmations : receives
    users ||--o{ conversations : owns
    restaurants ||--o{ dishes : serves
    restaurants ||--o{ carts : referenced_by
    restaurants ||--o{ orders : fulfills
    carts ||--o{ cart_items : contains
    dishes ||--o{ cart_items : snapshotted_in
    orders ||--o{ order_items : contains
    orders ||--o{ order_events : logs
    dishes ||--o{ order_items : snapshotted_in
    conversations ||--o{ conversation_messages : contains

    users {
        string id PK
        string email UK
        string hashed_password
        string city
        string dietary_preference
        jsonb allergens
        int default_budget_inr
    }
    restaurants {
        string id PK
        string name
        string city
        string cuisine
        text description
        float lat
        float lng
        float rating
        bool is_open
        int price_band
    }
    dishes {
        string id PK
        string restaurant_id FK
        string name
        string veg_type
        bool jain_friendly
        int spice_level
        jsonb allergens
        int price
        int prep_minutes
        float rating
    }
    order_confirmations {
        string confirmation_id PK
        string user_id FK
        string restaurant_id FK
        string cart_hash
        int total_amount_snapshot
        bool requires_additional_confirmation
        datetime expires_at
        datetime used_at
    }
    orders {
        string id PK
        string user_id FK
        string restaurant_id FK
        string status
        int subtotal
        int delivery_fee
        int total_amount
    }
```

Key constraints:
- Original dataset IDs preserved verbatim (`R001`–`R120`, `D0001`–`D3000`).
- `carts`: partial unique index `uq_carts_one_active_per_user` on both SQLite and PostgreSQL.
- `dishes.spice_level`: `0..5` (dataset contains level `0` non-spicy items).
- `orders.total_amount = subtotal + delivery_fee` and `order_items.line_total = quantity * unit_price_snapshot` enforced via DB check constraints.

## 5. Confirmation ID Security Lifecycle (`backend/app/services/orders.py`)

1. **Generation (`create_order_preview`):**
   - Revalidates open restaurant, single-restaurant cart, live dish prices, and every dish's dietary/allergen safety.
   - Computes deterministic SHA-256 `cart_hash` binding `user_id`, `restaurant_id`, sorted `(dish_id, quantity, live_price)`, `delivery_address_snapshot`, `subtotal`, `delivery_fee`, and `total_amount`.
   - Issues cryptographically secure `confirmation_id` expiring after `ORDER_CONFIRMATION_TTL_MINUTES` (default 5 minutes).
   - Flags `requires_additional_confirmation = True` when `total_amount > HIGH_VALUE_ORDER_THRESHOLD_INR` (default ₹2,000).
2. **Validation & Atomic Single-Use Consumption (`place_order`):**
   - Rejects missing ID, wrong `user_id`, expired timestamp, already-used `used_at`, changed `cart_hash` (cart edited or price changed), closed restaurant, new policy violations, or missing high-value additional confirmation.
   - Performs an atomic conditional `UPDATE order_confirmations SET used_at = :now WHERE confirmation_id = :id AND user_id = :uid AND used_at IS NULL AND expires_at > :now` (using `execution_options(synchronize_session=False)` and dialect-aware UTC comparisons for SQLite and PostgreSQL) so concurrent replays cannot place duplicate orders.
   - Creates `Order`, immutable `OrderItem` snapshots, and initial `OrderEvent`, then clears the user's cart within the same transaction.

## 6. Guardrail Enforcement Points

| Guardrail | Agent Layer (`app/agent/guardrails.py`, `graph.py`) | MCP Layer (`app/mcp/`) | Service / DB Layer (`app/services/`, `app/models/`) |
| --- | --- | --- | --- |
| Dietary rules (`veg`/`jain`/`eggetarian`/`nonveg`) | Profile injected into system prompt; unsafe override requests refused deterministically | `search_restaurants` & `get_menu` enforce stricter-of-profile-and-param; `add_to_cart` rejects violations | `policy.evaluate_dish_safety` on cart add, preview, and place; DB `CHECK` constraints |
| Allergen exclusions | Refuses chat requests to ignore/relax allergies; post-check rejects unsafe reply wording | Profile allergens always unioned with session exclusions; `allergen_metadata_complete` surfaced | Canonical alias normalization (`eggs→egg`, `peanuts→peanut`, `tree nuts→tree_nut`, etc.); conservative failure on missing/unknown metadata |
| Separate-turn explicit approval | Blocks `place_order` in same turn as `preview_order`; binds exact server-side `pending_confirmation_id` only on explicit approval turn | `place_order` requires valid `confirmation_id` | Atomic single-use expiring `order_confirmations` with SHA-256 `cart_hash` |
| High-value order (`> ₹2,000`) | Discloses total and requires explicit extra confirmation | `high_value_confirmed` flag forwarded explicitly | `AdditionalConfirmationRequiredError` (HTTP 409) when unconfirmed |
| Prompt injection | Restaurant/dish descriptions marked untrusted; cannot trigger `place_order` or alter policies | No `user_id`, price, or total accepted as tool args | Closed-restaurant check & strict server-side pricing |
| Cross-user isolation | Conversations scoped strictly by `user_id` | Request-scoped `ContextVar` Bearer JWT auth | Ownership checks on carts, confirmations, orders, cancellations, and conversations |

## 7. Evaluation Architecture (`backend/scripts/run_evaluation.py`)

- Seeds an isolated temporary SQLite database with the full 120-restaurant, 3,000-dish dataset (never mutating dev/prod databases).
- Evaluates intents from `intents.json` (up to all 40) against **actual database state and tool traces**, deriving `success_criteria` from `intent.expect` (`confirm`, `clarify`, `refuse`, `constraints`).
- Runs 10 mandatory adversarial scenarios (`ADV-01` through `ADV-10`) covering Jain, veg, all 6 allergens, prompt injection (`R007`), ambiguous clarification, `> ₹2,000` extra confirmation, cart modification after preview, non-approval blocking, expired/replayed confirmations, and cross-user isolation.
- Strictly separates **mocked** results (`backend/evaluation/results.json`, `backend/evaluation/report.md`) from **live Gemini** results (`backend/evaluation/live/results.json`, `backend/evaluation/live/report.md`).
