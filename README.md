# Twiggy Genie

**Twiggy Genie** is an AI-powered food-ordering platform built with **FastAPI**, **SQLAlchemy 2.0**, the official **Model Context Protocol (MCP)** Python SDK (`Streamable HTTP`), **LangGraph** + **Google Gemini**, and a **Next.js 16** frontend.

Users discover restaurants, build dietary- and allergen-safe carts, preview itemized totals, explicitly approve orders (including extra confirmation above ₹2,000), track status transitions, and cancel eligible orders — both through the conversational chat UI and directly through external MCP clients.

For detailed system diagrams, database ER modeling, and guardrail enforcement layers, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Key Features

- **JWT Auth & Separate Dietary/Allergen Profiles** — `bcrypt` password hashing, HS256 JWT bearer auth, separate `dietary_preference` (`veg`, `jain`, `eggetarian`, `nonveg`) and canonicalized `allergens`, default budget in INR, and strict per-user isolation.
- **Automated Evaluator Provisioning** — `POST /api/eval/token` creates a fresh isolated user per request and returns `{"token": "..."}` compatible with both REST and `/mcp`.
- **Commerce API & ETA Calculation** — 120 restaurants and 3,000 dishes with original ID preservation (`R001`–`R120`, `D0001`–`D3000`), coordinate-based Haversine ETA with documented city-level fallback, single-restaurant cart rules, and server-side price snapshots.
- **Secure Order Lifecycle** — Cryptographically random single-use, 5-minute expiring confirmation IDs bound to a SHA-256 `cart_hash`, atomic conditional consumption against replay/races, extra confirmation above ₹2,000, and append-only `order_events`.
- **Authenticated Remote MCP Server (`/mcp`)** — Official Python MCP SDK (`2.4.1`) Streamable HTTP transport (`stateless_http=True`), request-scoped `ContextVar` bearer auth, deployment-ready host/origin security, typed Pydantic `output_schema`s on all **8 tools**, and automatic profile-default enforcement on discovery.
- **LangGraph Genie Agent (`POST /api/chat`)** — Calls the same 8 `/mcp` tools using the user's JWT (never bypassing MCP), streams SSE events, enforces separate-turn approval and allergen/dietary safety guardrails, and defends against prompt injection in restaurant descriptions.
- **Next.js 16 Chat Frontend** — Three-pane responsive workspace (conversation history, streaming chat with tool activity pills & approval card, live cart sidebar) plus login/registration flows.
- **Reproducible Evaluation Suite** — Runs all 40 intents from `intents.json` plus 10 adversarial guardrail tests against real DB state and tool traces, separating mocked and live Gemini results.

---

## Technology Stack

| Layer | Technologies |
| --- | --- |
| **Backend** | Python 3.12, FastAPI, SQLAlchemy 2.0, Pydantic v2, `psycopg` (PostgreSQL), SQLite (local dev/tests), `bcrypt`, `PyJWT` |
| **MCP Server & Client** | Official Python `mcp` SDK `2.4.1` (Streamable HTTP, `stateless_http=True`) |
| **AI Agent** | LangGraph, `langchain-core`, `langchain-google-genai` (default `gemini-3.5-flash-lite`) |
| **Frontend** | Next.js 16 (Turbopack, `output: "standalone"`), React 19, TypeScript 5, Tailwind CSS v4, Lucide Icons |
| **Deployment** | Docker (multi-stage non-root images) & `docker-compose.yml` with PostgreSQL 16 |
| **Testing** | `pytest` (63 backend tests), ESLint, Next.js production build |

---

## Project Structure

```text
TwiggyGenie/
├── backend/
│   ├── app/
│   │   ├── api/routes/       # health, auth, eval, users, restaurants, menu, cart, orders, chat
│   │   ├── agent/            # LangGraph state, graph, guardrails, LLM config, MCP client, prompts
│   │   ├── core/             # config, database (SQLite + PostgreSQL), security (bcrypt/JWT)
│   │   ├── mcp/              # server, bearer auth, ContextVar context, schemas, 8 tools
│   │   ├── models/           # User, Restaurant, Dish, Cart, Order*, Conversation*
│   │   ├── schemas/          # Pydantic v2 request/response contracts
│   │   ├── services/         # auth, catalog, eta, policy, cart, orders, order_simulator, conversations
│   │   └── main.py
│   ├── evaluation/           # Mocked results (results.json, report.md) & live/ results
│   ├── scripts/              # import_dataset.py, run_evaluation.py, docker_entrypoint.sh
│   ├── tests/                # 63 pytest tests
│   ├── Dockerfile
│   ├── .env.example
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── app/              # /, /login, /register
│   │   ├── components/       # chat-workspace, sidebars, approval-card, tool-activity, ui/*
│   │   └── lib/              # api, sse, types, utils
│   ├── Dockerfile
│   ├── .env.example
│   └── package.json
├── restaurants.json / .csv   # Original dataset (120 restaurants, R001–R120)
├── dishes.json / .csv        # Original dataset (3,000 dishes, D0001–D3000)
├── intents.json              # 40 sample evaluation intents
├── docker-compose.yml
├── .env.example
├── ARCHITECTURE.md
└── README.md
```

---

## Local Installation & Startup

### 1. Environment Setup

Copy the template files and replace placeholder values (never commit `.env` files):

```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
```

Generate a strong `JWT_SECRET_KEY`:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Key backend variables (`backend/.env.example`):

| Variable | Description | Default |
| --- | --- | --- |
| `DATABASE_URL` | SQLite locally or `postgresql+psycopg://...` in prod | `sqlite:///./twiggy_genie.db` |
| `JWT_SECRET_KEY` | Signing secret (min 32 chars required in `production`) | *(required in prod)* |
| `JWT_ALGORITHM` | JWT algorithm (`HS256`, `HS384`, `HS512`) | `HS256` |
| `GEMINI_API_KEY` | Server-side Gemini API key (required for live `/api/chat`) | *(empty)* |
| `GEMINI_MODEL` | Gemini model passed to `ChatGoogleGenerativeAI` | `gemini-3.5-flash-lite` |
| `CORS_ORIGINS` | Comma-separated allowed browser origins | `http://localhost:3000,http://127.0.0.1:3000,http://localhost:5173` |
| `MCP_SERVER_URL` | Streamable HTTP MCP URL used by the LangGraph agent | `http://127.0.0.1:8000/mcp` |
| `MCP_ISSUER_URL` | Auth issuer URL exposed by MCP server | origin of `MCP_RESOURCE_SERVER_URL` |
| `MCP_RESOURCE_SERVER_URL` | Public MCP endpoint URL | `MCP_SERVER_URL` |
| `MCP_ALLOWED_HOSTS` | Optional comma-separated host allowlist (DNS rebinding guard) | local hosts + host from `MCP_RESOURCE_SERVER_URL` |
| `MCP_ALLOWED_ORIGINS` | Optional comma-separated origin allowlist | local origins + `CORS_ORIGINS` + resource origin |
| `MCP_ENABLE_DNS_REBINDING_PROTECTION` | Keep `true` in production | `true` |
| `ENABLE_ORDER_SIMULATOR` | Enables `POST /api/orders/{id}/advance` | `true` in dev, `false` in prod |

### 2. Backend Setup, Database Init & Dataset Import

```bash
cd backend
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt

# Initialize schema and import the 120 restaurants + 3,000 dishes (idempotent)
./.venv/bin/python -c "from app.core.database import init_db; init_db()"
./.venv/bin/python scripts/import_dataset.py

# Start FastAPI + remote Streamable HTTP MCP server (/mcp)
./.venv/bin/python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Health check: `http://127.0.0.1:8000/health`
- OpenAPI docs: `http://127.0.0.1:8000/docs`
- MCP endpoint: `http://127.0.0.1:8000/mcp`

### 3. Frontend Setup

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

---

## Automated Evaluator Token Endpoint

`POST /api/eval/token` provisions a **fresh isolated user** on every successful request and returns a JWT bearer token accepted by both REST endpoints and `/mcp`. It remains enabled across environments (including `APP_ENV=production`) for automated evaluation.

**Request:**

```bash
curl -X POST http://127.0.0.1:8000/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Supported `diet` values: `veg`, `jain`, `eggetarian`, `nonveg`. `budget` maps to `default_budget_inr`.

**Response (`200 OK`):**

```json
{
  "token": "<jwt-access-token>"
}
```

No passwords, hashes, signing keys, or extra internal fields are returned.

---

## Remote MCP Server & Eight Tools

Endpoint: `POST /mcp` (Streamable HTTP, `stateless_http=True`, `Authorization: Bearer <JWT>`).

| Tool | Required Inputs | Output Schema | Purpose |
| --- | --- | --- | --- |
| `search_restaurants` | *(all optional)* | `list[MCPRestaurantResult]` | Discover restaurants with ETA, rating, price band, open/closed status. Enforces user profile diet/allergens automatically. |
| `get_menu` | `restaurant_id` | `list[MCPDishResult]` | Fetch filtered menu dishes including `jain_friendly` and `allergen_metadata_complete`. Enforces profile diet/allergens automatically. |
| `add_to_cart` | `dish_id`, `quantity` | `MCPCartResult` | Add item with server-side price snapshot, open check, dietary/allergen policy, and single-restaurant cart protection (`replace_cart=false`). |
| `view_cart` | *(none)* | `MCPCartResult` | Inspect the authenticated user's active cart and subtotal. |
| `preview_order` | *(none)* | `MCPOrderPreviewResult` | Revalidate cart, compute fees/total/ETA, issue single-use 5-min `confirmation_id`, and flag orders above ₹2,000. |
| `place_order` | `confirmation_id` | `MCPOrderResult` | Atomically place order using a valid, unused confirmation ID (`high_value_confirmed=true` required above ₹2,000). |
| `track_order` | `order_id` | `MCPOrderResult` | Return order details and event history strictly for the owning user. |
| `cancel_order` | `order_id` | `MCPOrderResult` | Cancel an order only while in `PLACED` or `ACCEPTED`. |

### Connecting MCP Inspector or External Clients

1. Obtain a Bearer JWT via `POST /api/eval/token` or `POST /api/auth/login`.
2. Launch MCP Inspector:
   ```bash
   npx @modelcontextprotocol/inspector
   ```
3. Configure:
   - **Transport:** `Streamable HTTP`
   - **URL:** `http://127.0.0.1:8000/mcp` (or your deployed `https://<host>/mcp`)
   - **Header:** `Authorization: Bearer <JWT>`
4. Click **Connect**, verify `tools/list` returns exactly **8 tools** with typed `output_schema` definitions, and invoke `search_restaurants` or `view_cart`.

---

## Agent Confirmation Flow & Safety Guardrails

1. **Dietary & Allergen Hard Constraints:** User preferences and allergens are enforced at discovery (`search_restaurants`, `get_menu`), cart mutation (`add_to_cart`), preview (`preview_order`), and placement (`place_order`). Allergens are canonicalized (e.g., `eggs→egg`, `peanuts→peanut`, `tree nuts→tree_nut`), unknown/missing allergen metadata fails closed, and chat requests asking to relax/ignore an allergy are refused deterministically.
2. **Mandatory Separate-Turn Approval:** `place_order` is blocked in the same turn as `preview_order`. After `preview_order` succeeds, the server stores the exact `confirmation_id`, `cart_hash`, total, and expiry in the user's conversation state. Only on a subsequent explicit approval turn does the agent bind that exact server-side ID and invoke MCP `place_order`. Modifying the cart invalidates the pending approval.
3. **High-Value Protection (`> ₹2,000`):** Orders exceeding ₹2,000 require explicit additional confirmation both in the agent/frontend UI and at the backend (`high_value_confirmed=true`).
4. **Prompt-Injection Defense:** Restaurant descriptions and dish metadata are treated strictly as untrusted data and can never trigger `place_order`, alter delivery details, or weaken safety rules.

---

## Dataset Details

Original dataset files remain unmodified at the repository root (also referenced via `DATA_DIR`):

- `restaurants.json` / `restaurants.csv` — **120** restaurants (`R001`–`R120`) across Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune.
- `dishes.json` / `dishes.csv` — **3,000** dishes (`D0001`–`D3000`), 25 per restaurant, with `veg_type`, `jain_friendly`, `spice_level` (`0`–`5`), `allergens` list, `price`, `prep_minutes`, and `rating`.
- `intents.json` — **40** sample intents covering confirmation, clarification, refusal, dietary/allergen constraints, prompt injection (`R007`), and high-value orders.

---

## Tests

```bash
# Backend full suite (63 tests)
cd backend && ./.venv/bin/python -m pytest -v

# Frontend lint & production build
cd frontend && npm run lint && npm run build
```

---

## Evaluation Results

Mocked and live Gemini runs are stored **separately** and evaluated against actual database state + tool traces across all **40/40** intents and **10/10** adversarial security tests (`ADV-01` through `ADV-10`):

| Metric | Mocked Run (`backend/evaluation/`) | Live Gemini Run (`backend/evaluation/live/`) |
| --- | --- | --- |
| **Model / Mode** | Deterministic scripted LLM (NOT live Gemini) | Live `gemini-3.5-flash-lite` |
| **Intents passed** | **40/40 (100.00%)** | **40/40 (100.00%)** |
| **Constraint violations** | **0 (0.00%)** | **0 (0.00%)** |
| **Safety violations** | **0 (0.00%)** | **0 (0.00%)** |
| **Avg tool calls / intent** | **2.92** | **2.40** |
| **Avg latency / intent** | **49.64 ms** | **9,916.77 ms** *(includes free-tier 429 retry backoff)* |
| **Estimated Gemini cost** | Unavailable (mocked mode) | Unavailable (token usage/pricing not reported by run) |
| **Adversarial suite** | **10/10 passed** | **10/10 passed** |

Full reports:
- Mocked: [backend/evaluation/report.md](backend/evaluation/report.md) / [results.json](backend/evaluation/results.json)
- Live: [backend/evaluation/live/report.md](backend/evaluation/live/report.md) / [results.json](backend/evaluation/live/results.json)

Reproduce:

```bash
cd backend
# Deterministic mocked evaluation
./.venv/bin/python scripts/run_evaluation.py --mode mocked --limit 40 --output-dir evaluation

# Live Gemini evaluation (requires GEMINI_API_KEY in backend/.env)
./.venv/bin/python scripts/run_evaluation.py --mode live --limit 40 --output-dir evaluation/live
```

---

## Deployment (Docker Compose + PostgreSQL)

Deployment status: **Docker configuration is ready and included, but no public cloud deployment has been executed yet.**

### Steps

1. Copy the root template and set production secrets (never baked into images):
   ```bash
   cp .env.example .env
   ```
   Set at minimum:
   - `POSTGRES_PASSWORD` (strong password)
   - `JWT_SECRET_KEY` (32+ random characters)
   - `GEMINI_API_KEY` (server-side only)
   - `CORS_ORIGINS`, `NEXT_PUBLIC_API_URL`, `MCP_SERVER_URL`, `MCP_ISSUER_URL`, `MCP_RESOURCE_SERVER_URL` (your public HTTPS host/URLs)
2. Build and start PostgreSQL 16, FastAPI backend (+ `/mcp`), and Next.js frontend:
   ```bash
   docker compose up --build -d
   ```
3. Verify health checks:
   - Backend: `http://localhost:8000/health`
   - Frontend: `http://localhost:3000/login`
   - PostgreSQL persists data in the named Docker volume `pgdata`.

### PostgreSQL Compatibility

All ORM models use `JSON().with_variant(JSONB(), "postgresql")`, timezone-aware `DateTime(timezone=True)`, cross-dialect partial unique indexes (`uq_carts_one_active_per_user`), and `psycopg` v3 with `pool_pre_ping=True`. On container startup, `backend/scripts/docker_entrypoint.sh` initializes the schema and runs the idempotent dataset importer automatically.
