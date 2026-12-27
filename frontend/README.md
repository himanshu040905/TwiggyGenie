# Twiggy Genie Frontend

Next.js + TypeScript + Tailwind CSS conversational AI food-ordering frontend for **Twiggy Genie**.

## Setup & Run

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev
```

Open `http://localhost:3000`.

Make sure the FastAPI backend is running at `NEXT_PUBLIC_API_BASE_URL` (default `http://127.0.0.1:8000`) with `CORS_ORIGINS` allowing `http://localhost:3000` (already included in backend defaults).

## Build & Lint

```bash
npm run lint
npm run build
```

## Key Features

- **Authentication:** `/login` and `/register` pages integrated with `/api/auth/login`, `/api/auth/register`, and `/api/users/me` using Bearer JWTs. Expired/invalid tokens redirect cleanly to `/login?expired=1`.
- **Three-Pane Desktop Layout (with mobile drawers):**
  - Left sidebar: Twiggy Genie branding, New Chat, previous conversations (`/api/chat/sessions`), user dietary/allergen profile summary, and Sign out.
  - Main chat area: Welcome screen with suggested prompts, streaming SSE responses (`tool_start`, `tool_result`, `clarification`, `approval_required`, `order_placed`, `token`, `error`, `done`), tool activity summaries, error banners, and auto-scroll.
  - Right sidebar: Live cart summary synced with `/api/cart`, real quantity controls, remove button, subtotal/estimated delivery fee/total, empty state, and refresh button.
- **Explicit Order Approval UI:**
  - Displays an **Order Preview — Not placed yet** card with restaurant, itemized dishes, subtotal, delivery fee, final total, ETA, and expiration.
  - Orders above `₹2,000` require checking an explicit high-value confirmation box.
  - Approval always sends a normal message to `/api/chat` — the frontend never calls `/api/orders/place` directly.
