# Twiggy Genie Backend

FastAPI + SQLAlchemy 2.0 + Pydantic v2 backend foundation for **Twiggy Genie**.

## Structure

```text
backend/
  app/
    __init__.py
    main.py
    core/
      __init__.py
      config.py
      database.py
      security.py
    models/
      __init__.py
      restaurant.py
      dish.py
      user.py
    schemas/
      __init__.py
      restaurant.py
      dish.py
      user.py
    api/
      __init__.py
      routes/
        __init__.py
        auth.py
        health.py
        restaurants.py
        menu.py
        users.py
    services/
      __init__.py
      auth.py
      catalog.py
      data_importer.py
  scripts/
    import_dataset.py
  tests/
    test_auth.py
    test_health.py
    test_importer.py
  requirements.txt
  .env.example
  README.md
```

## Setup

Run all commands from the `backend/` directory.

### 1. Create virtual environment and install dependencies

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

### 2. Initialize the database

```bash
python scripts/import_dataset.py --init-db-only
```

### 3. Import the dataset

```bash
python scripts/import_dataset.py --strict
```

Notes on the dataset:
- In this workspace, `restaurants.json` and `dishes.json` currently sit at the repository root (`..`), while `data/raw/` is empty. Config checks `DATA_DIR` first, then `../data/raw`, then `..`.
- Exact dataset IDs (`R001`–`R120`, `D0001`–`D3000`) are preserved.
- `spice_level` in the actual dataset ranges from `0` to `5` (430 dishes have `0`).
- Restaurant `description` fields are stored as untrusted opaque data and are never interpreted as instructions.
- `vegetarian_only=true` uses the strict definition (restaurants with at least one dish and zero `egg`/`nonveg` dishes). In the v1 dataset, 0 restaurants are strictly vegetarian-only (13 have zero `nonveg` dishes but include `egg`; all 120 have between 5 and 23 `veg` dishes).

### 4. Start FastAPI

```bash
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Interactive OpenAPI docs: `http://localhost:8000/docs`

### 5. Run tests

```bash
pytest -v
```

## Authentication Setup

Generate a strong JWT secret and add it to `backend/.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

```env
JWT_SECRET_KEY=<your-generated-secret>
JWT_ALGORITHM=HS256
JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60
```

Passwords are hashed with `bcrypt` and never stored or returned in plaintext. Protected endpoints require `Authorization: Bearer <access_token>`.

In production (`APP_ENV=production`), startup token signing fails fast if `JWT_SECRET_KEY` is missing or shorter than 32 characters. In local development, if unset, an ephemeral process-local secret is used with a warning log.

### Example Auth & Profile Requests

Register a user:

```bash
curl -X POST http://localhost:8000/api/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "alice@example.com",
    "password": "StrongPassword123!",
    "full_name": "Alice Sharma",
    "city": "Bengaluru",
    "delivery_address": "12 MG Road, Bengaluru",
    "dietary_preference": "veg",
    "allergens": ["peanut", "dairy"],
    "default_budget_inr": 500
  }'
```

Login to obtain a JWT access token:

```bash
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{
    "email": "alice@example.com",
    "password": "StrongPassword123!"
  }'
```

Get the current user's profile:

```bash
curl http://localhost:8000/api/users/me \
  -H "Authorization: Bearer <access_token>"
```

Update the current user's profile:

```bash
curl -X PUT http://localhost:8000/api/users/me \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{
    "city": "Pune",
    "dietary_preference": "jain",
    "allergens": ["peanut"],
    "default_budget_inr": 650
  }'
```

## Endpoints

- `GET /health` — Application and database health status
- `POST /api/auth/register` — Register a new user account and dietary profile
- `POST /api/auth/login` — Authenticate and receive a JWT access token
- `GET /api/users/me` — Read the authenticated user's profile (JWT required)
- `PUT /api/users/me` — Update the authenticated user's profile (JWT required)
- `GET /api/restaurants` — List restaurants (`city`, `cuisine`, `vegetarian_only`, `min_rating`, `max_price_band`, `max_eta_minutes`, `user_lat`, `user_lng`)
- `GET /api/restaurants/{restaurant_id}` — Single restaurant details
- `GET /api/restaurants/{restaurant_id}/menu` — Restaurant dishes (`dietary_preference`, `exclude_allergens`, `max_eta_minutes`, `user_lat`, `user_lng`)
- `GET /api/stats` — Restaurant count, dish count, distinct cities, and distinct cuisines
- `GET /api/cart` — Read the authenticated user's active cart
- `POST /api/cart/items` — Add a dish (with optional `replace_cart: true` to switch restaurants)
- `PATCH /api/cart/items/{item_id}` — Update item quantity
- `DELETE /api/cart/items/{item_id}` — Remove an item from cart
- `DELETE /api/cart` — Clear the active cart
- `POST /api/orders/preview` — Validate cart, compute totals/ETA, and issue a 5-minute single-use confirmation ID
- `POST /api/orders/place` — Atomically place an order using a valid confirmation ID
- `GET /api/orders` — List the authenticated user's orders
- `GET /api/orders/{order_id}` — Read order details and full event history
- `POST /api/orders/{order_id}/cancel` — Cancel an order in `PLACED` or `ACCEPTED` status
- `POST /api/orders/{order_id}/advance` — Dev-only simulator step (disabled in production; ownership enforced)

## Order Lifecycle & Confirmation Security

Lifecycle transitions are strictly forward:

```text
PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
```

Cancellation is allowed only in `PLACED` or `ACCEPTED`. Every transition is appended to `order_events`.

### Confirmation ID Security Design

- `POST /api/orders/preview` generates a 256-bit CSPRNG `confirmation_id` (`secrets.token_urlsafe(32)`) stored in `order_confirmations` with a 5-minute TTL.
- The confirmation is bound to the authenticated `user_id` and a SHA-256 `cart_hash` covering `restaurant_id`, sorted `(dish_id, quantity, live_price)`, `delivery_address_snapshot`, `subtotal`, `delivery_fee`, and `total_amount`.
- Delivery fee: free when `subtotal >= 500` INR; flat `40` INR otherwise (configurable via `.env`).
- Orders with `total_amount > 2000` INR set `requires_additional_confirmation: true` and cannot be placed without `additional_confirmation: true`.
- `POST /api/orders/place` performs an atomic conditional `UPDATE order_confirmations SET used_at = :now WHERE confirmation_id = :cid AND user_id = :uid AND used_at IS NULL AND expires_at > :now` (plus `SELECT ... FOR UPDATE` on PostgreSQL), creates `orders`/`order_items`/`order_events`, and clears the cart inside one DB transaction.

### Example Order Preview & Placement Requests

Preview:

```bash
curl -X POST http://localhost:8000/api/orders/preview \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{}'
```

Place:

```bash
curl -X POST http://localhost:8000/api/orders/place \
  -H "Authorization: Bearer <access_token>" \
  -H "Content-Type: application/json" \
  -d '{
    "confirmation_id": "<confirmation_id_from_preview>",
    "additional_confirmation": false
  }'
```

### Order Simulator (Local Development)

Advance an order by one or more steps via CLI:

```bash
python scripts/simulate_order.py <order_id> --steps 1
```

Or in non-production environments via HTTP (ownership enforced):

```bash
curl -X POST http://localhost:8000/api/orders/<order_id>/advance \
  -H "Authorization: Bearer <access_token>"
```

## Remote MCP Server (Streamable HTTP)

Twiggy Genie exposes an authenticated remote MCP server using the official Python MCP SDK (`mcp` v2.4.1) and **Streamable HTTP** transport at:

```text
http://127.0.0.1:8000/mcp
```

### Architecture & Security Model

- **Stateless Streamable HTTP (`stateless_http=True`)** mounted directly at `/mcp` inside FastAPI with no trailing-slash redirect.
- **Request-scoped JWT auth (`Authorization: Bearer <JWT>`)** using `TwiggyBearerTokenVerifier` + MCP SDK's `BearerAuthBackend` and `RequireAuthMiddleware`, reusing `app.core.security.decode_access_token`.
- **Zero global mutable user state:** user identity is read from the SDK's per-task `ContextVar` (`get_access_token()`) inside `app/mcp/context.py`.
- **Zero `user_id` or price parameters:** no tool accepts `user_id`, `price`, `subtotal`, or `total_amount`.
- **No HTTP self-calls or duplicated logic:** every tool calls the existing `catalog`, `policy`, `cart`, and `orders` service functions directly using a short-lived DB session per call.
- **Consistent structured errors:** failures return MCP `is_error=true` results with JSON payloads (`{"error": true, "code": "...", "message": "..."}`).

### Exposed MCP Tools (8)

1. `search_restaurants` — Optional `city`, `cuisine`, `min_rating`, `max_price_band`, `max_eta_minutes`, `dietary_preference`, `exclude_allergens`.
2. `get_menu` — `restaurant_id`, optional `dietary_preference`, `exclude_allergens`, `max_eta_minutes`. Includes `allergen_metadata_complete` flag.
3. `add_to_cart` — `dish_id`, `quantity`, optional `replace_cart` (default `false`). Enforces open restaurant, dietary/allergen policy, positive quantity, and single-restaurant cart rule.
4. `view_cart` — No arguments. Returns the authenticated user's cart, line totals, subtotal, and status.
5. `preview_order` — No required arguments. Returns a 5-minute single-use `confirmation_id`, totals, ETA, and `requires_additional_confirmation` flag (`> ₹2,000`).
6. `place_order` — `confirmation_id`, optional `high_value_confirmed` (default `false`). Atomically validates and consumes the confirmation ID.
7. `track_order` — `order_id`. Returns order status, restaurant, items, total, ETA, and event history (owner only).
8. `cancel_order` — `order_id`. Cancels owned orders only in `PLACED` or `ACCEPTED` status.

### Example Tool Flow

1. `search_restaurants(city="Bengaluru", dietary_preference="jain", exclude_allergens=["gluten"])`
2. `get_menu(restaurant_id="R001", dietary_preference="jain", exclude_allergens=["gluten"])`
3. `add_to_cart(dish_id="D0005", quantity=2)`
4. `view_cart()`
5. `preview_order()` → returns `confirmation_id` and `requires_additional_confirmation`
6. Ask user for explicit approval (and extra approval if total `> ₹2,000`)
7. `place_order(confirmation_id="...", high_value_confirmed=...)`
8. `track_order(order_id="...")` (or `cancel_order(order_id="...")` while `PLACED`/`ACCEPTED`)

### MCP Inspector Verification

1. Start the backend server from `backend/`:
   ```bash
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```
2. Obtain a valid JWT token via `POST /api/auth/register` and `POST /api/auth/login`.
3. Launch MCP Inspector:
   ```bash
   npx @modelcontextprotocol/inspector
   ```
4. Select **Streamable HTTP** transport and connect to:
   ```text
   http://127.0.0.1:8000/mcp
   ```
5. Add header:
   ```text
   Authorization: Bearer <access_token>
   ```
6. Click **Connect**, verify initialization succeeds, list tools (confirm exactly 8 tools), run `search_restaurants` / `view_cart` / `add_to_cart`, and test disconnecting with a missing or invalid token to confirm `401 Unauthorized`.

## Genie AI Agent (LangGraph + Gemini + MCP Client)

The Genie agent lives in `backend/app/agent/` and communicates **exclusively** with the remote `/mcp` Streamable HTTP endpoint using the authenticated user's JWT bearer token.

### Configuration

Set these variables in `backend/.env`:

```env
GEMINI_API_KEY=<your-gemini-api-key>
GEMINI_MODEL=gemini-3.5-flash-lite
MCP_SERVER_URL=http://127.0.0.1:8000/mcp
```

### Chat Endpoints

- `POST /api/chat` — Authenticated SSE stream (`event: tool_start | tool_result | clarification | approval_required | order_placed | token | error | done`). Input: `{ "message": "...", "conversation_id": "<optional>" }`.
- `GET /api/chat/sessions` — List the authenticated user's saved conversations.
- `GET /api/chat/sessions/{conversation_id}` — Fetch full message history and non-secret state snapshot (owner only).

### Safety & Approval Guardrails

- Deterministic Python guardrails in `app/agent/guardrails.py` enforce:
  - No `place_order` in the same turn as `preview_order`.
  - No `place_order` without a pending preview and explicit user approval in the latest turn.
  - Exact `confirmation_id` match against the pending preview.
  - Cart modification via `add_to_cart` immediately invalidates any pending preview/approval.
  - Orders `> ₹2,000` require `high_value_confirmed=true` after explicit additional confirmation.
  - Persistent profile dietary and allergen restrictions cannot be relaxed by tool calls.
  - Retrieved tool outputs are wrapped in `[UNTRUSTED_TOOL_DATA]...[/UNTRUSTED_TOOL_DATA]` tags.
  - Tool traces and persisted state redact JWTs, API keys, passwords, and secrets.

## PostgreSQL Compatibility

To switch to PostgreSQL, set `DATABASE_URL` in `backend/.env`:

```env
DATABASE_URL=postgresql+psycopg://<db_user>:<db_password>@<db_host>:5432/<db_name>
```

`Dish.allergens` and `User.allergens` automatically map to `JSONB` on PostgreSQL and `JSON` on SQLite.
