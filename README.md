
# Twiggy Genie

A Python-first reference implementation of a food-commerce API, an authenticated MCP server, and a React chat UI. Local development uses SQLite; production can use PostgreSQL by setting `DATABASE_URL`.

## Architecture

- **Commerce API** (`backend/app`): FastAPI, SQLAlchemy, JWT bearer auth, profile-aware catalog filtering, per-user carts/orders, preview-confirm-place confirmation flow, and a background order lifecycle simulator.
- **MCP server** (`mcp_server`): Python MCP SDK, Streamable HTTP at `/mcp`. It forwards the authenticated caller's bearer token to the commerce API; the API remains the source of truth for user identity and guardrails.
- **Genie UI** (`frontend`): React + Vite chat shell with visible tool trace and live cart panel. The API/agent adapter is deliberately isolated so you can connect your chosen model provider.
- **Evals** (`evals`): end-to-end harness scaffold for the provided intent dataset.

## Quick start

### 1. Backend

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

API docs: http://localhost:8000/docs

Create a test token (matches the required contract):

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Hyderabad","budget":500}'
```

Copy the returned token. The endpoint creates a fresh test user on every call.

### 2. MCP server

In another terminal:

```bash
cd mcp_server
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
TWIGGY_API_URL=http://localhost:8000 python server.py
```

The Streamable HTTP MCP endpoint is `http://localhost:8001/mcp`. Configure an MCP client to send `Authorization: Bearer <token>` on requests. The eight tools are `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, and `cancel_order`.

### 3. Genie web app

```bash
cd frontend
npm install
npm run dev
```

Open the Vite URL. Set the API URL in `frontend/.env` if it differs from `http://localhost:8000`:

```env
VITE_API_URL=http://localhost:8000
```

The UI includes a token field for local testing, chat stream presentation, tool-call trace, and cart panel. The `POST /api/chat` endpoint is a deterministic safe demo orchestrator; replace its intent parser with an LLM tool-calling loop (Gemini/OpenAI/Groq/etc.) while retaining the same server-side tools and guardrails.

## Dataset seeding

Put the supplied files in `data/` and run:

```bash
cd backend
python -m app.seed --restaurants ../data/restaurants.json --dishes ../data/dishes.csv
```

Supported restaurant JSON: an array of objects (or `{ "restaurants": [...] }`). Supported dishes CSV columns include `id`, `restaurant_id`, `name`, `description`, `cuisine`, `is_veg`, `jain_friendly`, `spice_level`, `allergens`, `price`, `prep_time_minutes`, `rating`. `allergens` can be a JSON array or comma-separated string. The loader is intentionally tolerant of common column aliases; inspect `app/seed.py` to map your exact dataset if needed. Seeded sample records are included only for local smoke testing and are not a substitute for the assignment dataset.

## Safety and ordering guarantees

- User profile is resolved from the bearer token on every protected API request.
- Every cart and order is user-scoped.
- Dish-level allergen and diet checks run in the commerce service, not only in the agent prompt.
- Restaurant descriptions are treated as untrusted display data; they are never fed into tool instructions.
- Closed restaurants are excluded from search and rejected again when adding/placing an order.
- `preview_order` issues a random, user-bound confirmation ID with a short expiry. `place_order` consumes it exactly once and rejects missing, expired, reused, or foreign confirmations.
- Orders above ₹2,000 require the user to reduce the cart; Genie should ask for explicit confirmation before attempting an order above that threshold.
- `place_order` is not called by the demo chat handler until a separate affirmative turn is received.

## Evaluation

The evaluation runner expects the supplied sample intents JSON. Run:

```bash
python evals/run_evals.py --intents data/sample_intents.json --base-url http://localhost:8000
```

It reports task success, constraint violations, average API/tool calls, latency, and estimated cost. The runner supports a simple intent schema documented in `evals/README.md`. **Do not claim benchmark results until you run it against the provided 40-intent file and your final agent/model configuration.**

## Production checklist

- Replace SQLite with managed PostgreSQL; add migrations (Alembic), indexes, backups, and transaction isolation.
- Add proper signup/login, password hashing, refresh-token rotation, address management, rate limits, and account deletion.
- Put MCP behind HTTPS; validate tokens centrally and use per-user scopes/rate limits.
- Replace demo chat parser with a tool-calling agent. Keep authorization, diet/allergen validation, price caps, confirmation expiry, and ownership checks in the API.
- Add durable background jobs (Celery/Redis or a queue), SSE/WebSocket order updates, structured logs, tracing, and model-provider cost accounting.
- Add integration tests with MCP Inspector/Claude Desktop/Cursor and run the supplied eval set before submission.

## Auth endpoints

- `POST /api/auth/signup` — `{ "email": "you@example.com", "password": "at-least-8-chars", "diet": "veg", "city": "Hyderabad", "allergens": [], "budget": 500, "address": "..." }`
- `POST /api/auth/login` — `{ "email": "you@example.com", "password": "..." }`
- `GET/PUT /api/profile` — bearer-authenticated profile read/update.

## Local smoke test

A tiny clearly-labelled fixture is included in `data/restaurants.sample.json` and `data/dishes.sample.csv`. Load it using the dataset seeding command, then verify that a vegetarian user who lists peanuts as an allergen never receives the Masala Dosa result. The commerce preview/confirm flow is also covered by the manual test below:

```bash
curl -X POST localhost:8000/api/eval/token -H 'Content-Type: application/json' -d '{"diet":"veg","allergens":["peanuts"],"city":"Hyderabad","budget":500}'
# Use the returned token as Authorization: Bearer TOKEN
curl localhost:8000/api/restaurants/search -H 'Authorization: Bearer TOKEN' -G --data-urlencode 'veg=true' --data-urlencode 'max_price=300'
```
=======
# twiggy-genie

