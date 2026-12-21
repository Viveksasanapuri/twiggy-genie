"""Twiggy MCP server. Every tool call forwards the caller's bearer token to Commerce API."""
import os
import httpx
from mcp.server.fastmcp import FastMCP, Context
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

API=os.getenv("TWIGGY_API_URL","http://localhost:8000").rstrip("/")
mcp=FastMCP("Twiggy Genie",host="0.0.0.0",port=8001,stateless_http=True)

async def call_api(ctx: Context, method: str, path: str, *, params=None, body=None):
    req=ctx.request_context.request
    auth=req.headers.get("authorization")
    if not auth or not auth.lower().startswith("bearer "):
        raise ValueError("Missing bearer token. Create one with POST /api/eval/token.")
    async with httpx.AsyncClient(base_url=API,timeout=20) as client:
        resp=await client.request(method,path,headers={"Authorization":auth},params=params,json=body)
    if resp.is_error:
        try: detail=resp.json().get("detail",resp.text)
        except Exception: detail=resp.text
        raise ValueError(f"Commerce API {resp.status_code}: {detail}")
    return resp.json()

@mcp.tool()
async def search_restaurants(ctx: Context, city: str|None=None, cuisine: str|None=None, veg: bool|None=None, max_price: float|None=None, min_rating: float=0, max_eta_minutes: int|None=None, query: str|None=None) -> dict:
    """Search open restaurants and eligible dishes. Diet and allergens are enforced by the API."""
    params={k:v for k,v in locals().copy().items() if k in ("city","cuisine","veg","max_price","min_rating","max_eta_minutes","query") and v is not None}
    return await call_api(ctx,"GET","/api/restaurants/search",params=params)

@mcp.tool()
async def get_menu(ctx: Context, restaurant_id: str) -> dict:
    """Get a restaurant menu, including per-user availability."""
    return await call_api(ctx,"GET",f"/api/restaurants/{restaurant_id}/menu")

@mcp.tool()
async def add_to_cart(ctx: Context, dish_id: str, quantity: int=1) -> dict:
    """Add an eligible dish to the authenticated user's cart."""
    if quantity<1 or quantity>20: raise ValueError("quantity must be between 1 and 20")
    return await call_api(ctx,"POST","/api/cart/items",body={"dish_id":dish_id,"quantity":quantity})

@mcp.tool()
async def view_cart(ctx: Context) -> dict:
    """View the authenticated user's cart."""
    return await call_api(ctx,"GET","/api/cart")

@mcp.tool()
async def preview_order(ctx: Context) -> dict:
    """Validate the cart and return a short-lived confirmation ID. Always show this preview and wait for explicit yes."""
    return await call_api(ctx,"POST","/api/orders/preview",body={})

@mcp.tool()
async def place_order(ctx: Context, confirmation_id: str) -> dict:
    """Place an order only with a valid, unexpired, user-bound confirmation ID from preview_order."""
    return await call_api(ctx,"POST","/api/orders",body={"confirmation_id":confirmation_id})

@mcp.tool()
async def track_order(ctx: Context, order_id: str) -> dict:
    """Track an order owned by the authenticated user."""
    return await call_api(ctx,"GET",f"/api/orders/{order_id}")

@mcp.tool()
async def cancel_order(ctx: Context, order_id: str) -> dict:
    """Cancel an eligible order owned by the authenticated user."""
    return await call_api(ctx,"POST",f"/api/orders/{order_id}/cancel",body={})

if __name__=="__main__":
    mcp.run(transport="streamable-http")
