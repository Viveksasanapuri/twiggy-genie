"""
Twiggy Genie remote MCP server (Streamable HTTP transport).

Exposes 8 authenticated food-commerce tools backed by the FastAPI Commerce API.
Every request forwards the caller's Bearer token to the backend; business logic,
diet/allergen checks, confirmation safety, and authorization live in the backend.
"""
import logging
import os
import time
from pathlib import Path
from dotenv import load_dotenv
import httpx
import uvicorn
from mcp.server.fastmcp import FastMCP, Context
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

# Automatically load mcp_server/.env when running locally (existing env vars take precedence)
load_dotenv(Path(__file__).resolve().parent / ".env")

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("twiggy.mcp")

BACKEND_API_URL = (
    os.getenv("BACKEND_API_URL")
    or os.getenv("TWIGGY_API_URL")
    or "http://localhost:8000"
).rstrip("/")
PORT = int(os.getenv("PORT", "8001"))
HOST = os.getenv("HOST", "0.0.0.0")
REQUEST_TIMEOUT = float(os.getenv("BACKEND_TIMEOUT_SECONDS", "20"))

mcp = FastMCP("Twiggy Genie", host=HOST, port=PORT, stateless_http=True)


def _redact(params: dict) -> dict:
    sensitive = {"authorization", "token", "password", "secret", "api_key"}
    return {k: ("[REDACTED]" if k.lower() in sensitive else v) for k, v in (params or {}).items()}


async def call_api(ctx: Context, method: str, path: str, *, tool_name: str, params=None, body=None):
    req = ctx.request_context.request if ctx and ctx.request_context else None
    auth = req.headers.get("authorization") if req else None
    if not auth or not auth.lower().startswith("bearer "):
        raise ValueError("Missing Bearer token. Provide Authorization: Bearer <token>.")

    t0 = time.perf_counter()
    try:
        async with httpx.AsyncClient(base_url=BACKEND_API_URL, timeout=REQUEST_TIMEOUT) as client:
            resp = await client.request(
                method,
                path,
                headers={"Authorization": auth, "Accept": "application/json"},
                params=params,
                json=body,
            )
    except httpx.TimeoutException as exc:
        logger.error("tool=%s timeout contacting backend: %s", tool_name, exc)
        raise ValueError("Commerce API timed out. Please try again.")
    except httpx.RequestError as exc:
        logger.error("tool=%s network error contacting backend: %s", tool_name, exc)
        raise ValueError("Unable to reach the Commerce API right now.")

    latency_ms = (time.perf_counter() - t0) * 1000
    if resp.is_error:
        try:
            detail = resp.json().get("detail", resp.text)
        except Exception:
            detail = resp.text
        logger.warning(
            "tool=%s params=%s status=%s latency_ms=%.1f error=%s",
            tool_name,
            _redact(params or body or {}),
            resp.status_code,
            latency_ms,
            detail,
        )
        raise ValueError(f"Commerce API {resp.status_code}: {detail}")

    logger.info(
        "tool=%s params=%s status=%s latency_ms=%.1f",
        tool_name,
        _redact(params or body or {}),
        resp.status_code,
        latency_ms,
    )
    return resp.json()


@mcp.tool()
async def search_restaurants(
    ctx: Context,
    city: str | None = None,
    cuisine: str | None = None,
    veg: bool | None = None,
    vegan: bool | None = None,
    max_price: float | None = None,
    min_rating: float = 0,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    exclude_allergens: str | None = None,
    query: str | None = None,
) -> dict:
    """Search open restaurants and eligible dishes. Diet, allergens, and availability are enforced by the Commerce API."""
    if min_rating < 0 or min_rating > 5:
        raise ValueError("min_rating must be between 0 and 5")
    if max_price is not None and max_price < 0:
        raise ValueError("max_price must be non-negative")
    params = {
        k: v
        for k, v in {
            "city": city,
            "cuisine": cuisine,
            "veg": veg,
            "vegan": vegan,
            "max_price": max_price,
            "min_rating": min_rating,
            "max_eta_minutes": max_eta_minutes,
            "min_spice": min_spice,
            "max_spice": max_spice,
            "exclude_allergens": exclude_allergens,
            "query": query,
        }.items()
        if v is not None
    }
    items = await call_api(ctx, "GET", "/api/restaurants/search", tool_name="search_restaurants", params=params)
    return {"count": len(items), "results": items}


@mcp.tool()
async def get_menu(
    ctx: Context,
    restaurant_id: str,
    veg: bool | None = None,
    max_price: float | None = None,
    spice_level: int | None = None,
    query: str | None = None,
) -> dict:
    """Retrieve a restaurant's menu including per-user dietary/allergen eligibility and availability."""
    if not restaurant_id or not restaurant_id.strip():
        raise ValueError("restaurant_id is required")
    params = {
        k: v
        for k, v in {"veg": veg, "max_price": max_price, "spice_level": spice_level, "query": query}.items()
        if v is not None
    }
    return await call_api(
        ctx,
        "GET",
        f"/api/restaurants/{restaurant_id.strip()}/menu",
        tool_name="get_menu",
        params=params,
    )


@mcp.tool()
async def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> dict:
    """Add an eligible dish to the authenticated user's cart."""
    if not dish_id or not dish_id.strip():
        raise ValueError("dish_id is required")
    if quantity < 1 or quantity > 20:
        raise ValueError("quantity must be between 1 and 20")
    return await call_api(
        ctx,
        "POST",
        "/api/cart/items",
        tool_name="add_to_cart",
        body={"dish_id": dish_id.strip(), "quantity": quantity},
    )


@mcp.tool()
async def view_cart(ctx: Context) -> dict:
    """Retrieve the authenticated user's cart with subtotal, taxes, delivery fee, and payable total."""
    return await call_api(ctx, "GET", "/api/cart", tool_name="view_cart")


@mcp.tool()
async def preview_order(ctx: Context) -> dict:
    """Validate the cart and generate a short-lived, user-bound confirmation ID. Always show this preview and ask for explicit user confirmation."""
    return await call_api(ctx, "POST", "/api/orders/preview", tool_name="preview_order", body={})


@mcp.tool()
async def place_order(ctx: Context, confirmation_id: str, high_value_confirmed: bool = False) -> dict:
    """Place an order ONLY when supplied with a valid, unexpired, user-bound confirmation ID from preview_order. Orders above ₹2,000 require high_value_confirmed=True after renewed explicit approval."""
    if not confirmation_id or not confirmation_id.strip():
        raise ValueError("confirmation_id is required")
    return await call_api(
        ctx,
        "POST",
        "/api/orders",
        tool_name="place_order",
        body={"confirmation_id": confirmation_id.strip(), "high_value_confirmed": bool(high_value_confirmed)},
    )


@mcp.tool()
async def track_order(ctx: Context, order_id: str) -> dict:
    """Retrieve the current status and details of an order owned by the authenticated user."""
    if not order_id or not order_id.strip():
        raise ValueError("order_id is required")
    return await call_api(ctx, "GET", f"/api/orders/{order_id.strip()}", tool_name="track_order")


@mcp.tool()
async def cancel_order(ctx: Context, order_id: str) -> dict:
    """Cancel an eligible (PLACED or ACCEPTED) order owned by the authenticated user."""
    if not order_id or not order_id.strip():
        raise ValueError("order_id is required")
    return await call_api(ctx, "POST", f"/api/orders/{order_id.strip()}/cancel", tool_name="cancel_order", body={})


class BearerAuthMiddleware(BaseHTTPMiddleware):
    """Require Bearer token header on /mcp while leaving /health and /ready public."""

    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/mcp") and request.method != "OPTIONS":
            auth = request.headers.get("authorization", "")
            if not auth.lower().startswith("bearer ") or not auth.split(" ", 1)[1].strip():
                return JSONResponse(
                    status_code=401,
                    content={"detail": "Missing or invalid Authorization: Bearer <token> header"},
                )
        return await call_next(request)


async def health(request: Request):
    return JSONResponse({"status": "ok", "service": "twiggy-mcp-server"})


async def ready(request: Request):
    try:
        async with httpx.AsyncClient(base_url=BACKEND_API_URL, timeout=5.0) as client:
            r = await client.get("/health")
            backend_ok = r.status_code == 200
    except Exception:
        backend_ok = False
    status_code = 200 if backend_ok else 503
    return JSONResponse(
        {"status": "ready" if backend_ok else "degraded", "backend_reachable": backend_ok},
        status_code=status_code,
    )


def create_app():
    app = mcp.streamable_http_app()
    app.add_middleware(BearerAuthMiddleware)
    app.routes.insert(0, Route("/health", health, methods=["GET"]))
    app.routes.insert(1, Route("/ready", ready, methods=["GET"]))
    return app


app = create_app()

if __name__ == "__main__":
    uvicorn.run(app, host=HOST, port=PORT)
