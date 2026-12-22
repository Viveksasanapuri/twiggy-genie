# Twiggy Genie — Complete Local Setup & Run Guide

This guide explains how to run all three services (**Backend API**, **MCP Server**, and **React Frontend**) locally on your machine, including installations, database seeding, verification, and switching easily between **Local** and **Render** using `.env` files.

---

## 1. Prerequisites

Make sure these tools are installed:

- **Python 3.10+** (`python3 --version`)
- **Node.js 18+** & **npm** (`node --version && npm --version`)
- **Git** (optional, for version control)

> On this machine, Python (`backend/.venv`, `mcp_server/.venv`) and Node (`frontend/node_modules`) are already installed. If setting up on a fresh machine, follow the install commands below.

---

## 2. Switching Between Local and Render Using `.env`

All three services automatically load their `.env` file (gitignored — never committed to GitHub).

To switch between **Local** and **Render**, simply comment/uncomment the URL line in each `.env` file:

### `frontend/.env`
```env
# --- LOCAL (active) ---
VITE_API_URL=http://localhost:8000

# --- RENDER (uncomment to use Render backend) ---
# VITE_API_URL=https://YOUR-BACKEND-SERVICE.onrender.com
```
> Restart `npm run dev` whenever you edit `frontend/.env`.

### `mcp_server/.env`
```env
# --- LOCAL (active) ---
BACKEND_API_URL=http://localhost:8000

# --- RENDER (uncomment to use Render backend) ---
# BACKEND_API_URL=https://YOUR-BACKEND-SERVICE.onrender.com

HOST=0.0.0.0
PORT=8001
AUTH_SECRET_KEY=dev-only-local-secret-change-in-prod
```
> Restart the MCP server whenever you edit `mcp_server/.env`.

### `backend/.env`
```env
ENVIRONMENT=development
DATABASE_URL=sqlite:///./twiggy.db
ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,https://twiggy-genie-frontend.vercel.app
AUTH_SECRET_KEY=dev-only-local-secret-change-in-prod
ENABLE_ORDER_SIMULATOR=true
```
> For **Render production**, set `DATABASE_URL` (PostgreSQL), `ALLOWED_ORIGINS` (your Vercel URL), and a strong `AUTH_SECRET_KEY` in the **Render Dashboard → Environment** tab.

---

## 3. Run All 3 Services Locally (Open 3 Terminals)

All commands start from the repository folder:

```bash
cd "/Users/bobby/Downloads/Twiggy Genie/twiggy-genie-starter"
```

### Terminal 1 — FastAPI Commerce Backend (`http://localhost:8000`)

```bash
cd "/Users/bobby/Downloads/Twiggy Genie/twiggy-genie-starter/backend"

# First time only (skip if .venv already exists):
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# If already set up, just activate:
source .venv/bin/activate

# (Optional) Regenerate and re-seed the 120-restaurant / 3,000-dish synthetic dev dataset:
python ../data/generate_dev_dataset.py
python -m app.seed --restaurants ../data/restaurants.dev.json --dishes ../data/dishes.dev.csv --replace

# Start the backend server:
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Verify in browser:
- Health: http://localhost:8000/health
- Readiness (shows DB counts): http://localhost:8000/ready
- Swagger Docs: http://localhost:8000/docs

---

### Terminal 2 — Remote MCP Server (`http://localhost:8001/mcp`)

```bash
cd "/Users/bobby/Downloads/Twiggy Genie/twiggy-genie-starter/mcp_server"

# First time only (skip if .venv already exists):
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# If already set up, just activate:
source .venv/bin/activate

# Start the MCP server (reads BACKEND_API_URL & PORT from mcp_server/.env):
uvicorn server:app --reload --host 0.0.0.0 --port 8001
```

Verify:
- Health: http://localhost:8001/health
- Readiness (confirms MCP can reach Backend): http://localhost:8001/ready
- Streamable HTTP MCP Endpoint: `http://localhost:8001/mcp` *(requires `Authorization: Bearer <token>` header)*

---

### Terminal 3 — React + Vite Frontend (`http://localhost:5173`)

```bash
cd "/Users/bobby/Downloads/Twiggy Genie/twiggy-genie-starter/frontend"

# First time only (or after package.json changes):
npm install

# Start the dev server (reads VITE_API_URL from frontend/.env):
npm run dev
```

Open http://localhost:5173 in your browser.

---

## 4. Quick End-to-End Walkthrough in the Browser

1. Check the top-right badge reads **Commerce API connected** (green dot).
2. In the **Your Profile** panel (bottom right), choose diet/city/allergens/budget and click **Create test user**.
3. Try clicking a suggested prompt chip or typing:
   - `Spicy veg food under ₹300`
   - `Find food without peanuts`
   - `Show me highly rated biryani`
4. Click **+ Add to cart** on any dish card.
5. Click **Preview order** in the Live Cart panel.
6. Review the breakdown (Subtotal, GST 5%, Delivery fee, Total) and click **Confirm & Place Order**.
   - Orders above **₹2,000** will require renewed explicit confirmation.
7. Click **Track** or **Cancel** on the active order card.
8. Inspect the **MCP tool call trace** panel for real tool names, redacted inputs, status, and latency.

---

## 5. Run Automated Tests & Evals

```bash
# Backend unit & integration tests (12 tests)
cd "/Users/bobby/Downloads/Twiggy Genie/twiggy-genie-starter/backend"
.venv/bin/python -m unittest discover -s tests -v

# MCP server tests (all 8 tools + Bearer auth)
cd "/Users/bobby/Downloads/Twiggy Genie/twiggy-genie-starter/mcp_server"
.venv/bin/python -m unittest discover -s tests -v

# Frontend production build check
cd "/Users/bobby/Downloads/Twiggy Genie/twiggy-genie-starter/frontend"
npm run build

# 30-intent evaluation suite (with backend running on :8000)
cd "/Users/bobby/Downloads/Twiggy Genie/twiggy-genie-starter/evals"
../backend/.venv/bin/python run_evals.py \
  --intents ../data/sample_intents.json \
  --base-url http://localhost:8000 \
  --report-json report.json \
  --report-md report.md
```

---

## 6. Troubleshooting

| Issue | Fix |
| --- | --- |
| **API unreachable / CORS error in browser** | Ensure backend is running on port `8000`, `frontend/.env` has `VITE_API_URL=http://localhost:8000`, and restart `npm run dev`. |
| **Changes to `.env` didn't take effect** | Restart the corresponding server (`uvicorn` or `npm run dev`). |
| **`ModuleNotFoundError: No module named 'dotenv'`** | Activate the `.venv` and run `pip install -r requirements.txt`. |
| **MCP `/ready` returns 503** | Verify Backend is running and `BACKEND_API_URL` in `mcp_server/.env` matches it. |
| **MCP `/mcp` returns 401** | Include `Authorization: Bearer <token>` (copy token from `POST /api/eval/token`). |
| **Database missing tables / old schema** | Delete `backend/twiggy.db` and re-run `python -m app.seed --restaurants ../data/restaurants.dev.json --dishes ../data/dishes.dev.csv --replace`. |
