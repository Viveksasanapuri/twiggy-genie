# Twiggy Genie — Your AI Food Companion

An AI-powered food-ordering platform built with **React + Vite**, **FastAPI**, **SQLAlchemy** (SQLite locally / PostgreSQL in production), and a remote **Model Context Protocol (MCP)** server over **Streamable HTTP**.

## Architecture

```
React Frontend (Vercel)
        │  REST API (VITE_API_URL)
        ▼
FastAPI Commerce Backend (Render)  ◄── Internal REST API ──  Python MCP Server (Render)
        │                                                            ▲
        ▼                                                            │ Streamable HTTP + Bearer Auth
PostgreSQL / SQLite Database                                  AI Agent / MCP Client
```

- **`backend/`**: FastAPI commerce API owning all business logic, diet/allergen enforcement, cart math (subtotal, 5% GST, delivery fee), order confirmation safety, ₹2,000 high-value double-confirmation, prompt-injection defense, structured logging, request IDs, and order lifecycle simulator.
- **`mcp_server/`**: Official Python MCP SDK (`FastMCP`) remote server exposing 8 authenticated tools over Streamable HTTP (`/mcp`) with `/health` and `/ready` endpoints.
- **`frontend/`**: Responsive React + Vite chat UI with centralized API client (`src/api.js`), live API status indicator, dish cards, live cart with quantity controls, order preview & explicit confirmation cards, live order tracking/cancellation, tool-call trace, and editable user profile.
- **`data/`**: Contains the original sample fixtures plus a clearly labeled **synthetic development dataset generator** (`generate_dev_dataset.py` → 120 restaurants, 3,000 dishes) and 30 evaluation intents (`sample_intents.json`).
- **`evals/`**: Evaluation harness generating machine-readable (`report.json`) and human-readable (`report.md`) reports.

## Local Development

### 1. Backend (FastAPI)

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
# Seed synthetic dev dataset (120 restaurants, 3,000 dishes)
python ../data/generate_dev_dataset.py
python -m app.seed --restaurants ../data/restaurants.dev.json --dishes ../data/dishes.dev.csv --replace
# Run API
uvicorn app.main:app --reload --port 8000
```

- Swagger docs: http://localhost:8000/docs
- Health: http://localhost:8000/health
- Readiness: http://localhost:8000/ready

### 2. MCP Server (Streamable HTTP)

```bash
cd mcp_server
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
BACKEND_API_URL=http://localhost:8000 PORT=8001 uvicorn server:app --host 0.0.0.0 --port 8001
```

- MCP endpoint: `http://localhost:8001/mcp` (requires `Authorization: Bearer <token>`)
- Health: `http://localhost:8001/health`

Exposed MCP tools:
1. `search_restaurants`
2. `get_menu`
3. `add_to_cart`
4. `view_cart`
5. `preview_order`
6. `place_order` (requires valid, unexpired, user-bound `confirmation_id`; `high_value_confirmed=True` if total > ₹2,000)
7. `track_order`
8. `cancel_order`

### 3. Frontend (React + Vite)

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

## Key API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` / `/ready` | Service health and DB readiness |
| `POST` | `/api/eval/token` | Create a test user & return bearer token |
| `POST` | `/api/auth/signup` / `/api/auth/login` | Account registration & login |
| `GET`/`PUT` | `/api/profile` | Read or update dietary preferences, allergens, budget, address |
| `GET` | `/api/restaurants/search` | Search eligible dishes with diet/allergen/price/spice/rating/ETA filters |
| `GET` | `/api/restaurants` / `/api/restaurants/{id}` | List or inspect restaurants |
| `GET` | `/api/restaurants/{id}/menu` | Restaurant menu with per-user eligibility |
| `GET` | `/api/dishes/search` / `/api/dishes/{id}` | Dish search & detail |
| `GET`/`POST`/`PATCH`/`DELETE` | `/api/cart`, `/api/cart/items`, `/api/cart/items/{dish_id}` | Full cart CRUD with subtotal, 5% GST, delivery fee |
| `POST` | `/api/orders/preview` | Validate cart & issue short-lived confirmation ID |
| `POST` | `/api/orders` | Place order with valid confirmation ID (enforces ₹2,000 double-confirm) |
| `GET` | `/api/orders` / `/api/orders/{id}` | List or track orders owned by caller |
| `POST` | `/api/orders/{id}/cancel` | Cancel eligible (`PLACED`/`ACCEPTED`) order |
| `POST` | `/api/chat` | Guardrail-enforced conversational ordering orchestrator |
| `GET` | `/api/logs/tools` | Recent redacted tool-call logs |

## Environment Variables

**Backend (`backend/.env.example`)**
- `DATABASE_URL` — `sqlite:///./twiggy.db` locally, PostgreSQL URI in production
- `ALLOWED_ORIGINS` — comma-separated trusted frontend origins
- `AUTH_SECRET_KEY` — secret key placeholder (set a strong random value in production)
- `ENVIRONMENT` — `development` or `production`

**MCP Server (`mcp_server/.env.example`)**
- `BACKEND_API_URL` — URL of the deployed FastAPI backend
- `AUTH_SECRET_KEY` — secret key placeholder
- `PORT` — server port (default `8001`, assigned automatically by Render)

**Frontend (`frontend/.env.example`)**
- `VITE_API_URL` — URL of the deployed FastAPI backend (never put private tokens in `VITE_` vars)

## Testing & Evaluations

```bash
# Backend unit & integration tests
cd backend && .venv/bin/python -m unittest discover -s tests -v

# MCP server tests (all 8 tools + bearer auth)
cd mcp_server && .venv/bin/python -m unittest discover -s tests -v

# Frontend production build
cd frontend && npm run build

# 30-intent evaluation suite (against running backend on :8000)
cd evals && ../backend/.venv/bin/python run_evals.py --intents ../data/sample_intents.json --base-url http://localhost:8000
```

## Production Deployment

- **Render Blueprint**: Connect the repo and use `render.yaml` to deploy:
  - `twiggy-genie-backend` (`rootDir: backend`, `uvicorn app.main:app --host 0.0.0.0 --port $PORT`)
  - `twiggy-genie-mcp` (`rootDir: mcp_server`, `uvicorn server:app --host 0.0.0.0 --port $PORT`)
  - `twiggy-genie-db` (Managed PostgreSQL)
- **Vercel**: Import `frontend/` with `VITE_API_URL` pointing to your Render backend URL. `frontend/vercel.json` is preconfigured.
- After deploying, add the exact Vercel URL to `ALLOWED_ORIGINS` on the backend service and set `BACKEND_API_URL` on the MCP service.

## Dataset Notice

`data/restaurants.dev.json` (120 restaurants) and `data/dishes.dev.csv` (3,000 dishes) are **synthetic development fixtures** created by `data/generate_dev_dataset.py` for local testing and verification. To load an official dataset, run:

```bash
cd backend
python -m app.seed --restaurants ../data/restaurants.json --dishes ../data/dishes.csv --replace
```
