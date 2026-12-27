# Twiggy Genie

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=next.js&logoColor=white)
![TypeScript](https://img.shields.io/badge/TypeScript-5-3178C6?logo=typescript&logoColor=white)
![MCP](https://img.shields.io/badge/MCP-Streamable%20HTTP%202.4.1-3358D4)
![LangGraph](https://img.shields.io/badge/LangGraph-1.0+-1C3C3C)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)

**Twiggy Genie** is an AI-powered conversational food-ordering application that lets users discover restaurants, explore menus, manage carts, preview itemized totals, explicitly approve orders, and track or cancel simulated orders through natural language.

Every commerce action performed by the AI assistant flows through an authenticated remote **Model Context Protocol (MCP)** server (`Streamable HTTP`) rather than bypassing backend validation. Dietary restrictions, allergen exclusions, server-side pricing, single-use confirmation IDs, and high-value approval checks (`> ₹2,000`) are enforced deterministically across the backend.

> **Note:** Ordering, delivery ETA progression, and delivery status updates are simulated for demonstration and evaluation. No real payments or restaurant dispatches occur.

**Repository:** [himanshu040905/TwiggyGenie](https://github.com/himanshu040905/TwiggyGenie) · **Deep-dive design:** [ARCHITECTURE.md](ARCHITECTURE.md)

---

## Table of Contents

- [Project Overview](#project-overview)
- [Architecture](#architecture)
- [MCP Tools](#mcp-tools)
- [Application Workflow](#application-workflow)
- [Technology Stack](#technology-stack)
- [Deployment](#deployment)
- [Local Setup Instructions](#local-setup-instructions)
- [Authentication & Demo Account](#authentication--demo-account)
- [Demo Walkthrough & Evaluation](#demo-walkthrough--evaluation)
- [API Endpoints](#api-endpoints)
- [Dataset Details](#dataset-details)
- [Project Structure](#project-structure)
- [Tests](#tests)
- [Guardrails & Safety Model](#guardrails--safety-model)

---

## Project Overview

Twiggy Genie pairs a conversational AI ordering interface with a strict, deterministic commerce backend:

- **Natural-language ordering:** Search by city, cuisine, rating, price band, delivery ETA, spice preference, and dietary constraints through multi-turn conversations.
- **Persistent dietary & allergen safety:** User profiles store `dietary_preference` (`veg`, `jain`, `eggetarian`, `nonveg`) separately from canonicalized `allergens`. Discovery, cart updates, previews, and order placement enforce these rules automatically.
- **Human-in-the-loop order approval:** The agent cannot place an order in the same turn it generates a preview. Every order requires explicit separate-turn user approval tied to an expiring, single-use `confirmation_id` and SHA-256 `cart_hash`—plus extra confirmation for orders exceeding ₹2,000.
- **External MCP interoperability:** Any Streamable HTTP MCP client (such as MCP Inspector) can connect directly to `/mcp` using a Bearer JWT and call the exact same eight typed tools used by the built-in LangGraph agent.

---

## Architecture

### System Responsibilities

| Component | Responsibility |
| --- | --- |
| **Next.js, React & TypeScript Frontend** (`frontend/`) | Responsive three-pane workspace (conversation history, streaming chat with tool-activity pills and order preview/approval card, live cart sidebar), plus login/registration screens. Communicates with the backend over HTTPS REST and SSE using a Bearer JWT. |
| **Python FastAPI Backend** (`backend/app/api/`) | Exposes REST APIs for health, authentication, profiles, evaluator token provisioning, discovery, menus, carts, orders, and streaming chat (`POST /api/chat`). Shares SQLAlchemy services with the MCP server. |
| **LangGraph AI Agent** (`backend/app/agent/`) | Manages typed conversation state across turns, orchestrates tool selection and multi-step execution, applies deterministic pre/post guardrails (separate-turn approval, allergen override refusal, prompt-injection defense), and calls `/mcp` using the authenticated user's JWT. |
| **Gemini API** (`backend/app/agent/llm.py`) | Provides LLM reasoning and tool calling via `ChatGoogleGenerativeAI` (server-side only, default model `gemini-3.5-flash-lite`). |
| **Remote MCP Server** (`backend/app/mcp/`) | Official Python `mcp` SDK (`2.4.1`) mounted at `/mcp` using Streamable HTTP transport (`stateless_http=True`). Validates `Authorization: Bearer <JWT>` per request into a task-scoped `ContextVar`, enforces configurable host/origin DNS rebinding protection, and exposes eight tools with typed Pydantic `output_schema` definitions. |
| **PostgreSQL Database** (SQLite locally) | Persists users, restaurants, dishes, carts, cart items, orders, order items, single-use order confirmations, append-only order events, conversations, and messages. JSON columns use `JSON().with_variant(JSONB(), "postgresql")`. |
| **JWT Authentication** (`backend/app/core/security.py`) | `bcrypt` password hashing and HS256/HS384/HS512 JWT access tokens (`sub`, `type="access"`, `iat`, `exp`, `jti`) shared consistently across REST and MCP. |
| **Docker & Render Deployment** | Multi-stage non-root Dockerfiles for both services. The backend Dockerfile builds from the repository root, bakes `restaurants.json` and `dishes.json` into `/data/`, initializes the DB schema, and runs an idempotent dataset import at startup. |

### Architecture Diagram

```mermaid
flowchart LR
    U["User<br/>(Browser or External MCP Client)"]
    FE["Next.js Frontend<br/>(React + TypeScript)"]
    API["FastAPI Backend<br/>(/api/* REST + SSE)"]
    AGENT["LangGraph Agent<br/>(Gemini + Guardrails)"]
    MCP["Remote MCP Server<br/>(/mcp Streamable HTTP)"]
    SVC["Commerce APIs &<br/>Business Logic Services"]
    DB[("PostgreSQL / SQLite")]

    U -->|HTTPS + UI interaction| FE
    FE -->|REST / SSE + Bearer JWT| API
    U -.->|Direct MCP + Bearer JWT| MCP
    API -->|POST /api/chat| AGENT
    AGENT -->|MCP tool calls + User JWT| MCP
    MCP -->|Service calls| SVC
    API -->|Service calls| SVC
    SVC -->|SQLAlchemy 2.0| DB

    DB -->|Query results / snapshots| SVC
    SVC -->|Validated records & errors| MCP
    MCP -->|Typed tool results| AGENT
    AGENT -->|SSE: tool_start, tool_result,<br/>approval_required, token, done| API
    API -->|Streaming response & UI state| FE
    FE -->|Chat reply, tool activity,<br/>cart & approval card| U
```

For database ER diagrams, confirmation-ID state handling, and detailed guardrail enforcement tables, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## MCP Tools

The remote MCP server exposes **exactly eight tools** over Streamable HTTP at `/mcp`. Every request requires `Authorization: Bearer <JWT>`. No tool accepts `user_id`, prices, or totals as arguments—the authenticated user is resolved per request from the JWT into a request-scoped `ContextVar`.

| Tool | Required Inputs | Typed Output Model | Purpose |
| --- | --- | --- | --- |
| `search_restaurants` | *(all optional)* | `list[MCPRestaurantResult]` | Search restaurants by city, cuisine, rating, price band (`1–4`), max ETA, dietary preference, and excluded allergens. Returns open/closed status and ETA estimates. |
| `get_menu` | `restaurant_id` | `list[MCPDishResult]` | Fetch menu dishes for a restaurant with dietary, allergen, and max ETA filters. Exposes `jain_friendly`, `spice_level`, `allergens`, and `allergen_metadata_complete`. |
| `add_to_cart` | `dish_id`, `quantity` | `MCPCartResult` | Add a dish with server-side price snapshot. Enforces restaurant open status, dietary/allergen safety, positive quantity, and single-restaurant cart rules (`replace_cart=false` by default). |
| `view_cart` | *(none)* | `MCPCartResult` | Return the authenticated user's active cart with restaurant info, items, unit prices, line totals, and subtotal. |
| `preview_order` | *(none)* | `MCPOrderPreviewResult` | Revalidate cart items, prices, open status, and policy; compute subtotal, delivery fee, total, and ETA; issue a 5-minute single-use `confirmation_id`; flag orders above ₹2,000. |
| `place_order` | `confirmation_id` | `MCPOrderResult` | Atomically place an order using an unexpired, unused `confirmation_id` from `preview_order`. Requires `high_value_confirmed=true` for orders above ₹2,000. |
| `track_order` | `order_id` | `MCPOrderResult` | Return status, restaurant, items, total, ETA, timestamps, and event history strictly for the owning user. |
| `cancel_order` | `order_id` | `MCPOrderResult` | Cancel an order belonging to the authenticated user while it is still in `PLACED` or `ACCEPTED`. |

### Authenticated Access & Multi-Step Agent Execution

- **Automatic profile enforcement on discovery:** When external clients or the agent call `search_restaurants` or `get_menu`, the server reads the authenticated user's profile and automatically applies `dietary_preference` and `allergens` when optional arguments are omitted. Narrowing is allowed (e.g., a `nonveg` user requesting `veg`), while widening/bypassing is blocked (a `jain` user requesting `nonveg` stays restricted to `jain`, and profile allergens are always unioned with session exclusions).
- **Multi-step orchestration:** For a request like *"find vegetarian food in Bengaluru under ₹300, add two dishes, and let me review before ordering"*, the LangGraph agent chains `search_restaurants → get_menu → add_to_cart → view_cart → preview_order`, streaming `tool_start` / `tool_result` SSE events to the frontend and pausing at `approval_required` until the user explicitly confirms in a separate turn.

### Connecting with MCP Inspector

1. Obtain a JWT via `POST /api/auth/login` or `POST /api/eval/token`.
2. Start MCP Inspector:
   ```bash
   npx @modelcontextprotocol/inspector
   ```
3. Configure:
   - **Transport:** `Streamable HTTP`
   - **URL:** `https://twiggy-genie-api-o8uy.onrender.com/mcp` *(or `http://127.0.0.1:8000/mcp` locally)*
   - **Header:** `Authorization: Bearer <JWT>`
4. Click **Connect**, inspect `tools/list` (8 tools with typed `output_schema`s), and invoke read-only or cart tools.

---

## Application Workflow

```mermaid
sequenceDiagram
    actor User
    participant FE as Next.js Frontend
    participant API as FastAPI + LangGraph Agent
    participant MCP as Remote MCP Server (/mcp)
    participant DB as Database

    User->>FE: Register / Log in
    FE->>API: POST /api/auth/register or /api/auth/login
    API->>DB: Verify bcrypt hash & fetch profile
    API-->>FE: JWT Bearer access token

    User->>FE: "Find safe dinner options & add to cart"
    FE->>API: POST /api/chat (Bearer JWT)
    API->>MCP: search_restaurants / get_menu / add_to_cart / view_cart
    MCP->>DB: Enforce diet/allergen policy & price snapshots
    MCP-->>API: Typed tool results
    API-->>FE: SSE tool_start, tool_result, token, done

    User->>FE: "Preview my order"
    FE->>API: POST /api/chat
    API->>MCP: preview_order
    MCP->>DB: Store 5-min confirmation_id + SHA-256 cart_hash
    MCP-->>API: Order preview (not placed yet)
    API-->>FE: SSE approval_required (same-turn place_order blocked)

    User->>FE: Clicks "Approve & Place Order"
    FE->>API: POST /api/chat ("Yes, I approve placing this order.")
    API->>MCP: place_order (exact server-side confirmation_id)
    MCP->>DB: Atomic consume confirmation, create order, clear cart
    MCP-->>API: Order PLACED
    API-->>FE: SSE order_placed + order ID

    User->>FE: Track / Cancel order
    FE->>API: POST /api/chat (track_order / cancel_order)
    API->>MCP: Verify ownership & allowed state transition
    MCP-->>API: Order details / event history
```

1. **Registration & Login:** Users register with email, password, city, optional delivery address, `dietary_preference`, `allergens`, and `default_budget_inr`.
2. **JWT Authentication:** Every protected REST and `/mcp` call validates the Bearer token's signature, expiration, `type="access"`, `sub`, and user existence.
3. **Restaurant Discovery & Menu Retrieval:** Filters by city, cuisine, rating, price band, ETA (prep time + coordinate Haversine travel estimate with city-level fallback), diet, and allergens.
4. **Cart Management:** One active cart per user, strictly single-restaurant (switching requires explicit `replace_cart=true`), open-restaurant validation, and server-side price snapshots.
5. **Order Preview:** Revalidates every item against live prices and user safety rules, calculates subtotal/delivery fee/total/ETA, and generates a 5-minute single-use `confirmation_id`.
6. **Explicit Order Confirmation:** Same-turn placement is blocked. Users must approve in a separate turn (and additionally confirm orders above ₹2,000). Editing the cart invalidates the pending preview.
7. **Order Placement:** Atomically marks the `confirmation_id` as used, creates immutable `order_items` and an initial `order_events` record, and clears the cart inside a single transaction.
8. **Tracking & Cancellation:** Orders progress through the simulated lifecycle (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) and can be cancelled only while in `PLACED` or `ACCEPTED`.

---

## Technology Stack

| Category | Technologies |
| --- | --- |
| **Frontend** | Next.js `16.5.3` (Turbopack, `output: "standalone"`), React `19.3.1`, TypeScript `5`, Tailwind CSS `v4`, `lucide-react`, `class-variance-authority`, `clsx`, `tailwind-merge` |
| **Backend API** | Python `3.12`, FastAPI, Uvicorn, Pydantic v2, `python-dotenv`, `email-validator`, `httpx` |
| **AI & Orchestration** | LangGraph, `langchain-core`, `langchain-google-genai` (default `gemini-3.5-flash-lite`) |
| **Protocol Layer** | Official Python `mcp` SDK `2.4.1` (Streamable HTTP transport, `stateless_http=True`) |
| **Database & ORM** | SQLAlchemy `2.0`, PostgreSQL (`psycopg[binary]` v3) for production, SQLite for local dev/testing |
| **Authentication & Security** | `bcrypt`, `PyJWT` (`HS256`/`HS384`/`HS512`), MCP DNS rebinding protection |
| **Deployment & Tooling** | Docker (multi-stage non-root images), Docker Compose, Render, `pytest`, ESLint |

---

## Deployment

The frontend and backend are deployed **separately on Render** as Docker web services and communicate over HTTPS.

| Service | URL |
| --- | --- |
| **Live Backend API** | https://twiggy-genie-api-o8uy.onrender.com |
| **Backend Health Check** | https://twiggy-genie-api-o8uy.onrender.com/health |
| **Remote MCP Endpoint** | https://twiggy-genie-api-o8uy.onrender.com/mcp |
| **Frontend** | `<DEPLOYED_FRONTEND_URL>` *(replace with live Render frontend URL once confirmed)* |

### Render Container Configuration

- **Backend (`backend/Dockerfile`):**
  - **Runtime:** Docker
  - **Root Directory:** *(leave blank — repository root)* so `restaurants.json` and `dishes.json` are copied directly into `/data/` inside the image.
  - **Dockerfile Path:** `backend/Dockerfile`
  - **Health Check Path:** `/health`
  - **Startup:** `backend/scripts/docker_entrypoint.sh` initializes database tables, runs the idempotent dataset import (`120` restaurants, `3,000` dishes), and launches `uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"` as non-root `appuser`.
  - **Required Env Vars:** `DATABASE_URL` (PostgreSQL `postgresql+psycopg://...`), `JWT_SECRET_KEY` (≥ 32 chars), `GEMINI_API_KEY`, `CORS_ORIGINS` (your deployed frontend HTTPS origin), `MCP_ISSUER_URL`, `MCP_RESOURCE_SERVER_URL`, `MCP_SERVER_URL`.
- **Frontend (`frontend/Dockerfile`):**
  - **Runtime:** Docker
  - **Root Directory:** `frontend`
  - **Build Arg / Env:** `NEXT_PUBLIC_API_BASE_URL=https://twiggy-genie-api-o8uy.onrender.com` (inlined by Next.js during `npm run build`).
  - **Health Check Path:** `/login`

---

## Local Setup Instructions

### 1. Prerequisites

- Python `3.12+`
- Node.js `20+` (or `22` matching the Dockerfile) and `npm`
- A Google Gemini API key (required for live `/api/chat` responses)
- PostgreSQL `16` *(optional locally — SQLite is the default local development database)*

### 2. Environment Variables

Copy the existing templates and replace placeholders locally (never commit `.env` or `.env.local` files):

```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
```

Generate a strong `JWT_SECRET_KEY`:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

**Backend (`backend/.env.example`):**

| Variable | Description | Example / Default |
| --- | --- | --- |
| `APP_NAME` | FastAPI title | `Twiggy Genie API` |
| `APP_VERSION` | API version | `0.1.0` |
| `APP_ENV` | `development`, `test`, or `production` | `development` |
| `DEBUG` | FastAPI debug flag | `false` |
| `LOG_LEVEL` | Logging verbosity | `INFO` |
| `DATABASE_URL` | SQLite locally or PostgreSQL (`postgresql+psycopg://...`) | `sqlite:///./twiggy_genie.db` |
| `CORS_ORIGINS` | Comma-separated allowed browser origins | `http://localhost:3000,http://localhost:5173` *(code default also includes `http://127.0.0.1:3000`)* |
| `JWT_SECRET_KEY` | Signing secret (≥ 32 chars required in `production`) | *(placeholder in template)* |
| `JWT_ALGORITHM` | `HS256`, `HS384`, or `HS512` | `HS256` |
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | Token TTL in minutes | `60` |
| `DELIVERY_FEE_INR` | Standard delivery fee in INR | `40` |
| `FREE_DELIVERY_MIN_INR` | Subtotal threshold for free delivery | `500` |
| `HIGH_VALUE_ORDER_THRESHOLD_INR` | Extra confirmation threshold | `2000` |
| `ORDER_CONFIRMATION_TTL_MINUTES` | Confirmation ID expiry | `5` |
| `ENABLE_ORDER_SIMULATOR` | Enables `POST /api/orders/{order_id}/advance` | `true` *(defaults `false` in `production`)* |
| `GEMINI_API_KEY` | Server-side Gemini API key | *(placeholder in template)* |
| `GEMINI_MODEL` | Model passed to `ChatGoogleGenerativeAI` | `gemini-3.5-flash-lite` |
| `MCP_SERVER_URL` | Streamable HTTP MCP URL used by the LangGraph agent | `http://127.0.0.1:8000/mcp` |
| `MCP_ISSUER_URL` | Auth issuer URL for MCP server | `http://127.0.0.1:8000` |
| `MCP_RESOURCE_SERVER_URL` | Resource server URL for MCP | `http://127.0.0.1:8000/mcp` |
| `MCP_ALLOWED_HOSTS` | Optional comma-separated host allowlist | *(auto-derived when blank)* |
| `MCP_ALLOWED_ORIGINS` | Optional comma-separated origin allowlist | *(auto-derived when blank)* |
| `MCP_ENABLE_DNS_REBINDING_PROTECTION` | Keep `true` in production | `true` |
| `DATA_DIR` | Directory containing dataset JSON files | `..` *(or `/data` in Docker)* |
| `RESTAURANTS_FILE` | Restaurants JSON filename | `restaurants.json` |
| `DISHES_FILE` | Dishes JSON filename | `dishes.json` |

**Frontend (`frontend/.env.example`):**

| Variable | Description | Default |
| --- | --- | --- |
| `NEXT_PUBLIC_API_BASE_URL` | Base URL of the FastAPI backend | `http://127.0.0.1:8000` |

### 3. Run the Backend Locally

```bash
cd backend
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt

# Initialize schema and import 120 restaurants + 3,000 dishes (idempotent)
./.venv/bin/python -c "from app.core.database import init_db; init_db()"
./.venv/bin/python scripts/import_dataset.py

# Start FastAPI + Streamable HTTP MCP server (/mcp)
./.venv/bin/python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

- Health check: `http://127.0.0.1:8000/health`
- Swagger UI: `http://127.0.0.1:8000/docs`
- MCP endpoint: `http://127.0.0.1:8000/mcp`

### 4. Run the Frontend Locally

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:3000`.

### 5. Run with Docker Compose (Local Full Stack + PostgreSQL)

Copy the root `.env.example` to `.env`, set your placeholders (`POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `GEMINI_API_KEY`), and run:

```bash
docker compose up --build -d
```

- Backend builds from the repository root (`context: .`, `dockerfile: backend/Dockerfile`) with datasets included in `/data/`.
- PostgreSQL 16 persists data in the `pgdata` Docker volume.
- Note: Pass `--build-arg NEXT_PUBLIC_API_BASE_URL=http://localhost:8000` if building the frontend image directly for local use.

---

## Authentication & Demo Account

Users can register a new account via `/register` (`POST /api/auth/register`) or sign in via `/login` (`POST /api/auth/login`) using JWT bearer authentication. Passwords are stored exclusively as `bcrypt` hashes, and tokens are never returned in tool traces or chat responses.

### Demo Evaluator Account

| Field | Value |
| --- | --- |
| **Email** | `twiggytesting@gmail.com` |
| **Password** | `Twiggytest@1` |
| **Allergies** | `peanut`, `tree nut`, `dairy`, `gluten`, `shellfish`, `egg`, `soy` |

### Automated Evaluator Token Endpoint (`POST /api/eval/token`)

Creates a **fresh isolated user** on every successful request and returns a JWT bearer token accepted by REST and `/mcp`. Remains enabled across environments (including `production`):

```bash
curl -X POST https://twiggy-genie-api-o8uy.onrender.com/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{
    "diet": "veg",
    "allergens": ["peanut"],
    "city": "Bengaluru",
    "budget": 500
  }'
```

Supported `diet` values: `veg`, `jain`, `eggetarian`, `nonveg`. `budget` maps to `default_budget_inr`.

Response (`200 OK`):

```json
{
  "token": "<jwt-access-token>"
}
```

---

## Demo Walkthrough & Evaluation

### Quick Evaluator Walkthrough

1. **Register or log in** using `/register`, `/login`, or the demo account above.
2. **Search restaurants:** Ask *"Find me a vegetarian restaurant in Bengaluru delivering within 30 minutes."* Watch the `search_restaurants` activity pill appear.
3. **Explore menus:** Ask *"Show me the menu for the top match."* Safe dishes respect your profile diet and allergies automatically.
4. **Add dishes to the cart:** Ask *"Add two of the recommended dish to my cart."* Verify the right-side cart panel updates with server-calculated pricing.
5. **Preview an order:** Ask *"Preview my order."* Genie displays the itemized preview card (`Not placed yet`), delivery fee, total, ETA, and 5-minute validity.
6. **Confirm and place:** Click **Approve & Place Order** (sending approval as a separate turn to `/api/chat`). Orders above ₹2,000 require checking the additional confirmation box first.
7. **Track or cancel:** Ask *"Where is my order?"* or *"Cancel my order."* Early orders (`PLACED` / `ACCEPTED`) can be cancelled; later simulated states reject cancellation.

> All orders, delivery fees, ETAs, and lifecycle transitions are simulated. No real payments or restaurant dispatches occur.

### Reproducible Evaluation Results

`backend/scripts/run_evaluation.py` runs all **40 intents** from `intents.json` plus **10 adversarial security scenarios** (`ADV-01` through `ADV-10`) against actual database state and tool traces. Mocked and live Gemini runs are stored separately:

| Metric | Mocked Run ([report.md](backend/evaluation/report.md)) | Live Gemini Run ([live/report.md](backend/evaluation/live/report.md)) |
| --- | --- | --- |
| **Mode / Model** | Deterministic scripted LLM *(not live Gemini)* | Live `gemini-3.5-flash-lite` |
| **Intents passed** | **40/40 (100.00%)** | **40/40 (100.00%)** |
| **Constraint violations** | **0 (0.00%)** | **0 (0.00%)** |
| **Safety violations** | **0 (0.00%)** | **0 (0.00%)** |
| **Avg tool calls / intent** | **2.92** | **2.40** |
| **Avg latency / intent** | **49.64 ms** | **9,916.77 ms** *(includes free-tier 429 retry backoff)* |
| **Estimated Gemini cost** | Unavailable (mocked mode) | Unavailable (token usage/pricing not reported by run) |
| **Adversarial suite** | **10/10 passed** | **10/10 passed** |

Reproduce locally:

```bash
cd backend
./.venv/bin/python scripts/run_evaluation.py --mode mocked --limit 40 --output-dir evaluation
./.venv/bin/python scripts/run_evaluation.py --mode live --limit 40 --output-dir evaluation/live
```

---

## API Endpoints

| Group | Method & Path | Description |
| --- | --- | --- |
| **Health** | `GET /health` | Application and database connectivity status |
| **Auth** | `POST /api/auth/register` | Register user account & dietary profile |
| **Auth** | `POST /api/auth/login` | Authenticate and receive Bearer JWT |
| **Eval** | `POST /api/eval/token` | Provision fresh isolated evaluator user & return `{"token": "..."}` |
| **Profile** | `GET /api/users/me`, `PUT /api/users/me` | Read or update authenticated user's profile |
| **Discovery** | `GET /api/restaurants`, `GET /api/restaurants/{restaurant_id}`, `GET /api/restaurants/{restaurant_id}/menu`, `GET /api/stats` | Restaurant discovery (filters: `city`, `cuisine`, `vegetarian_only`, `min_rating`, `max_price_band`, `max_eta_minutes`), menus, and dataset stats |
| **Cart** | `GET /api/cart`, `POST /api/cart/items`, `PATCH /api/cart/items/{item_id}`, `DELETE /api/cart/items/{item_id}`, `DELETE /api/cart` | Authenticated single-restaurant cart management |
| **Orders** | `POST /api/orders/preview`, `POST /api/orders/place`, `GET /api/orders`, `GET /api/orders/{order_id}`, `POST /api/orders/{order_id}/cancel` | Secure order preview, atomic placement, tracking, and cancellation |
| **Simulator** | `POST /api/orders/{order_id}/advance` | Advance simulated order status (enabled when `ENABLE_ORDER_SIMULATOR=true`) |
| **Chat** | `POST /api/chat`, `GET /api/chat/sessions`, `GET /api/chat/sessions/{conversation_id}` | SSE-streaming LangGraph agent and user-scoped conversation history |
| **MCP** | `POST /mcp` | Authenticated Streamable HTTP MCP server (8 typed tools) |

---

## Dataset Details

Original dataset files remain unmodified at the repository root:

- `restaurants.json` / `restaurants.csv` — **120** restaurants (`R001`–`R120`) across Bengaluru, Mumbai, Delhi, Hyderabad, Chennai, and Pune.
- `dishes.json` / `dishes.csv` — **3,000** dishes (`D0001`–`D3000`), 25 per restaurant, with `veg_type`, `jain_friendly`, `spice_level` (`0–5`), `allergens`, `price`, `prep_minutes`, and `rating`.
- `intents.json` — **40** sample intents covering dietary safety, allergens, clarification, prompt injection (`R007`), high-value orders (`> ₹2,000`), and confirmation flows.

---

## Project Structure

```text
TwiggyGenie/
├── backend/
│   ├── app/
│   │   ├── api/routes/       # health, auth, eval, users, restaurants, menu, cart, orders, chat
│   │   ├── agent/            # LangGraph state, graph, guardrails, LLM config, MCP client, prompts
│   │   ├── core/             # config, database (SQLite/PostgreSQL), security (bcrypt/JWT)
│   │   ├── mcp/              # server, bearer auth, ContextVar context, schemas, 8 tools
│   │   ├── models/           # User, Restaurant, Dish, Cart, Order*, Conversation*
│   │   ├── schemas/          # Pydantic v2 contracts
│   │   ├── services/         # auth, catalog, eta, policy, cart, orders, order_simulator, conversations
│   │   └── main.py
│   ├── evaluation/           # Mocked results & live/ Gemini results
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
├── restaurants.json / .csv
├── dishes.json / .csv
├── intents.json
├── docker-compose.yml
├── .env.example
├── .dockerignore
├── ARCHITECTURE.md
└── README.md
```

---

## Tests

```bash
# Full backend pytest suite (63 tests)
cd backend && ./.venv/bin/python -m pytest -v

# Frontend ESLint & production build
cd frontend && npm run lint && npm run build
```

---

## Guardrails & Safety Model

- **Hard dietary & allergen enforcement:** Checked at discovery (`search_restaurants`, `get_menu`), cart mutation (`add_to_cart`), preview (`preview_order`), and placement (`place_order`). Allergens are canonicalized (e.g., `eggs → egg`, `peanuts → peanut`, `tree nuts → tree_nut`), incomplete/unknown allergen metadata fails closed, and chat requests asking to bypass or temporarily relax allergies are refused deterministically.
- **Separate-turn explicit approval:** `place_order` is blocked in the same turn as `preview_order`. The exact server-side `confirmation_id`, `cart_hash`, total, and expiry are persisted and reused only after explicit approval in a subsequent turn.
- **High-value threshold (`> ₹2,000`):** Requires explicit additional confirmation both in the UI/agent flow and on the backend (`high_value_confirmed=true`).
- **Prompt-injection defense:** Restaurant descriptions and dish text are treated strictly as untrusted data and can never trigger `place_order`, alter delivery details, or weaken policies.
- **Strict user isolation:** Request-scoped `ContextVar` auth in `/mcp` plus ownership checks on carts, confirmations, orders, cancellations, and chat sessions.
