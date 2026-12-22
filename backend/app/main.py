import asyncio
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Request, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from .db import ensure_schema, get_db, SessionLocal
from .models import User, Restaurant, Dish, Order, Confirmation, ToolCallLog
from .schemas import (
    EvalProfile,
    SignupInput,
    LoginInput,
    ProfileUpdateInput,
    AddInput,
    UpdateCartItemInput,
    PlaceOrderInput,
    ChatInput,
)
from .security import create_token, current_user, hash_password, verify_password, redact_secrets
from . import commerce

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("twiggy.api")

ENVIRONMENT = os.getenv("ENVIRONMENT", "development").lower()
ENABLE_SIMULATOR = os.getenv("ENABLE_ORDER_SIMULATOR", "true").lower() in ("1", "true", "yes")
BACKEND_DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEFAULT_RESTAURANTS_PATH = BACKEND_DATA_DIR / "restaurants.dev.json"
DEFAULT_DISHES_PATH = BACKEND_DATA_DIR / "dishes.dev.csv"


@contextmanager
def _startup_seed_lock(lock_path: Path):
    """Best-effort inter-process file lock so concurrent workers do not seed simultaneously."""
    try:
        import fcntl
    except ImportError:
        yield
        return

    lock_file = None
    locked = False
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_file = open(lock_path, "w", encoding="utf-8")
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        locked = True
    except OSError:
        if lock_file is not None:
            lock_file.close()
            lock_file = None

    try:
        yield
    finally:
        if lock_file is not None:
            if locked:
                try:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
                except OSError:
                    pass
            lock_file.close()


def ensure_catalog_seeded(
    restaurants_path: Path = DEFAULT_RESTAURANTS_PATH,
    dishes_path: Path = DEFAULT_DISHES_PATH,
) -> dict:
    """
    Safely initialize catalog records on startup without deleting user/cart/order data.

    - Both tables populated (> 0): skip seeding.
    - Both tables empty (0): import existing JSON/CSV with replace=False.
    - Partial catalog (one empty, one populated): safely merge missing records with replace=False.
    """
    from . import seed  # Local import avoids circular imports at module load time

    lock_path = restaurants_path.parent / ".twiggy.seed.lock"
    with _startup_seed_lock(lock_path):
        db = SessionLocal()
        try:
            restaurant_count = db.query(Restaurant).count()
            dish_count = db.query(Dish).count()
        finally:
            db.close()

        if restaurant_count > 0 and dish_count > 0:
            logger.info(
                "Catalog already populated (%d restaurants, %d dishes) — skipping auto-seed.",
                restaurant_count,
                dish_count,
            )
            return {
                "seeded": False,
                "restaurants": restaurant_count,
                "dishes": dish_count,
                "reason": "already_populated",
            }

        missing = [str(p) for p in (restaurants_path, dishes_path) if not p.is_file()]
        if missing:
            raise FileNotFoundError(
                f"Cannot auto-seed Twiggy Genie catalog; missing dataset file(s): {', '.join(missing)}"
            )

        if restaurant_count == 0 and dish_count == 0:
            logger.info(
                "Catalog is empty — auto-seeding from %s and %s (replace=False).",
                restaurants_path,
                dishes_path,
            )
            reason = "empty_catalog"
        else:
            logger.warning(
                "Partial catalog detected (%d restaurants, %d dishes) — running non-destructive recovery seed (replace=False).",
                restaurant_count,
                dish_count,
            )
            reason = "partial_recovery"

        seed.load(str(restaurants_path), str(dishes_path), replace=False)

        db = SessionLocal()
        try:
            new_r = db.query(Restaurant).count()
            new_d = db.query(Dish).count()
        finally:
            db.close()

        logger.info("Auto-seed verified: %d restaurants, %d dishes in database.", new_r, new_d)
        return {
            "seeded": True,
            "restaurants": new_r,
            "dishes": new_d,
            "reason": reason,
        }


def parse_allowed_origins() -> list[str]:
    env_origins = os.getenv("ALLOWED_ORIGINS", "")
    defaults = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "https://twiggy-genie-frontend.vercel.app",
        "https://twiggy-genie-frontend-qqq0ppq8b-personal-8f27.vercel.app",
    ]
    parsed = [o.strip().rstrip("/") for o in env_origins.split(",") if o.strip()]
    # Preserve order, deduplicate
    return list(dict.fromkeys(parsed + defaults))


async def _order_simulator():
    try:
        while True:
            await asyncio.sleep(15)
            db = SessionLocal()
            try:
                commerce.advance_orders(db)
            except Exception as exc:
                logger.warning("Order simulator tick error: %s", exc)
            finally:
                db.close()
    except asyncio.CancelledError:
        logger.info("Order simulator stopped cleanly")


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_schema()
    ensure_catalog_seeded()
    task = asyncio.create_task(_order_simulator()) if ENABLE_SIMULATOR else None
    logger.info("Twiggy Commerce API started (env=%s)", ENVIRONMENT)
    try:
        yield
    finally:
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(
    title="Twiggy Genie Commerce API",
    version="1.0.0",
    description="AI-powered food ordering commerce backend with strict diet, allergen, budget, and confirmation guardrails.",
    lifespan=lifespan,
)

# Explicit trusted origins + Vercel preview regex (never wildcard '*' with credentials)
allowed_origins = parse_allowed_origins()
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=r"^https://twiggy-genie(?:-[a-z0-9-]+)?\.vercel\.app$",
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID", "Accept"],
    expose_headers=["X-Request-ID"],
)


@app.middleware("http")
async def request_context_middleware(request: Request, call_next):
    req_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
    request.state.request_id = req_id
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        logger.exception("Unhandled error request_id=%s %s %s", req_id, request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "request_id": req_id},
            headers={"X-Request-ID": req_id},
        )
    latency_ms = (time.perf_counter() - start) * 1000
    response.headers["X-Request-ID"] = req_id
    logger.info("%s %s -> %s (%.1fms) req_id=%s", request.method, request.url.path, response.status_code, latency_ms, req_id)
    return response


@app.get("/health", tags=["System"])
def health():
    return {"status": "ok", "service": "twiggy-commerce-api", "environment": ENVIRONMENT}


@app.get("/ready", tags=["System"])
def ready(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        restaurants = db.query(Restaurant).count()
        dishes = db.query(Dish).count()
        return {
            "status": "ready",
            "database": "connected",
            "restaurants": restaurants,
            "dishes": dishes,
            "environment": ENVIRONMENT,
        }
    except Exception as exc:
        logger.error("Readiness check failed: %s", exc)
        raise HTTPException(status_code=503, detail="Database unavailable")


@app.post("/api/eval/token", tags=["Auth"])
def eval_token(profile: EvalProfile, db: Session = Depends(get_db)):
    user = User(
        token=create_token(),
        diet=profile.diet,
        allergens=[a.strip().lower() for a in profile.allergens if a.strip()],
        city=profile.city.strip() or "Hyderabad",
        budget=profile.budget,
        address=profile.address.strip(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {
        "token": user.token,
        "profile": _profile_payload(user),
    }


def _profile_payload(user: User) -> dict:
    return {
        "user_id": user.id,
        "email": user.email,
        "city": user.city,
        "diet": user.diet,
        "allergens": user.allergens or [],
        "budget": user.budget,
        "address": user.address or "",
    }


@app.post("/api/auth/signup", tags=["Auth"], status_code=201)
def signup(data: SignupInput, db: Session = Depends(get_db)):
    email = data.email.strip().lower()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(
        email=email,
        password_hash=hash_password(data.password),
        token=create_token(),
        diet=data.diet,
        city=data.city.strip() or "Hyderabad",
        allergens=[a.strip().lower() for a in data.allergens if a.strip()],
        budget=data.budget,
        address=data.address.strip(),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"token": user.token, "profile": _profile_payload(user)}


@app.post("/api/auth/login", tags=["Auth"])
def login(data: LoginInput, db: Session = Depends(get_db)):
    email = data.email.strip().lower()
    user = db.query(User).filter_by(email=email).first()
    if not user or not user.password_hash or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    user.token = create_token()
    db.commit()
    return {"token": user.token, "profile": _profile_payload(user)}


@app.get("/api/profile", tags=["Profile"])
def get_profile(user: User = Depends(current_user)):
    return _profile_payload(user)


@app.put("/api/profile", tags=["Profile"])
def update_profile(data: ProfileUpdateInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if data.city is not None:
        user.city = data.city.strip() or user.city
    if data.diet is not None:
        user.diet = data.diet
    if data.allergens is not None:
        user.allergens = [a.strip().lower() for a in data.allergens if a.strip()]
    if data.budget is not None:
        user.budget = data.budget
    if data.address is not None:
        user.address = data.address.strip()
    db.commit()
    db.refresh(user)
    return _profile_payload(user)


@app.get("/api/restaurants/search", tags=["Catalog"])
def search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    veg: bool | None = None,
    vegan: bool | None = None,
    max_price: float | None = Query(default=None, ge=0),
    min_rating: float = Query(default=0, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, ge=1),
    min_spice: int | None = Query(default=None, ge=1, le=5),
    max_spice: int | None = Query(default=None, ge=1, le=5),
    exclude_allergens: str | None = None,
    include_closed: bool = False,
    query: str | None = None,
    request: Request = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    start = time.perf_counter()
    filters = {
        "city": city,
        "cuisine": cuisine,
        "veg": veg,
        "vegan": vegan,
        "max_price": max_price,
        "min_rating": min_rating,
        "max_eta_minutes": max_eta_minutes,
        "min_spice": min_spice,
        "max_spice": max_spice,
        "exclude_allergens": [x.strip() for x in exclude_allergens.split(",")] if exclude_allergens else [],
        "include_closed": include_closed,
        "query": query,
    }
    results = commerce.search(db, user, filters)
    commerce.log_tool_call(
        db,
        user,
        "search_restaurants",
        {k: v for k, v in filters.items() if v not in (None, [], False, 0)},
        "ok",
        f"{len(results)} dish match(es)",
        (time.perf_counter() - start) * 1000,
        getattr(request.state, "request_id", "") if request else "",
    )
    return results


@app.get("/api/restaurants", tags=["Catalog"])
def list_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    min_rating: float = Query(default=0, ge=0, le=5),
    include_closed: bool = False,
    query: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return commerce.search_restaurant_list(
        db,
        user,
        {"city": city, "cuisine": cuisine, "min_rating": min_rating, "include_closed": include_closed, "query": query},
    )


@app.get("/api/restaurants/{restaurant_id}", tags=["Catalog"])
def get_restaurant(restaurant_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = db.get(Restaurant, restaurant_id)
    if not r:
        raise HTTPException(status_code=404, detail="Restaurant not found")
    return {
        "restaurant_id": r.id,
        "name": r.name,
        "description": commerce.display_safe_text(r.description),
        "city": r.city,
        "cuisines": r.cuisines or [],
        "rating": r.rating,
        "price_range": getattr(r, "price_range", "₹₹") or "₹₹",
        "is_open": r.is_open,
        "dish_count": len(r.dishes),
        "untrusted_content_flagged": commerce.has_prompt_injection(r.description),
    }


@app.get("/api/restaurants/{restaurant_id}/menu", tags=["Catalog"])
def get_menu(
    restaurant_id: str,
    veg: bool | None = None,
    max_price: float | None = Query(default=None, ge=0),
    spice_level: int | None = Query(default=None, ge=1, le=5),
    query: str | None = None,
    request: Request = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    start = time.perf_counter()
    r = db.get(Restaurant, restaurant_id)
    if not r or r.city.lower() != user.city.lower():
        raise HTTPException(status_code=404, detail="Restaurant not found in your city")
    dishes = []
    q_low = (query or "").strip().lower()
    for d in r.dishes:
        if veg is not None and d.is_veg != veg:
            continue
        if max_price is not None and d.price > max_price:
            continue
        if spice_level is not None and d.spice_level < spice_level:
            continue
        if q_low and q_low not in d.name.lower() and q_low not in (d.description or "").lower():
            continue
        dishes.append(commerce.dish_dict(d, r, user))
    payload = {
        "restaurant_id": r.id,
        "name": r.name,
        "description": commerce.display_safe_text(r.description),
        "is_open": r.is_open,
        "rating": r.rating,
        "price_range": getattr(r, "price_range", "₹₹") or "₹₹",
        "cuisines": r.cuisines or [],
        "dishes": dishes,
        "untrusted_content_flagged": commerce.has_prompt_injection(r.description),
    }
    commerce.log_tool_call(
        db,
        user,
        "get_menu",
        {"restaurant_id": restaurant_id},
        "ok",
        f"{len(dishes)} dish(es) returned",
        (time.perf_counter() - start) * 1000,
        getattr(request.state, "request_id", "") if request else "",
    )
    return payload


@app.get("/api/dishes/search", tags=["Catalog"])
def search_dishes(
    query: str | None = None,
    veg: bool | None = None,
    vegan: bool | None = None,
    max_price: float | None = Query(default=None, ge=0),
    min_spice: int | None = Query(default=None, ge=1, le=5),
    min_rating: float = Query(default=0, ge=0, le=5),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    return commerce.search(
        db,
        user,
        {"query": query, "veg": veg, "vegan": vegan, "max_price": max_price, "min_spice": min_spice, "min_rating": min_rating},
    )


@app.get("/api/dishes/{dish_id}", tags=["Catalog"])
def get_dish(dish_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    d = db.get(Dish, dish_id)
    if not d:
        raise HTTPException(status_code=404, detail="Dish not found")
    r = db.get(Restaurant, d.restaurant_id)
    return commerce.dish_dict(d, r, user)


@app.post("/api/cart/items", tags=["Cart"])
def add_to_cart(data: AddInput, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    start = time.perf_counter()
    res = commerce.add(db, user, data.dish_id, data.quantity)
    commerce.log_tool_call(
        db,
        user,
        "add_to_cart",
        {"dish_id": data.dish_id, "quantity": data.quantity},
        "ok",
        f"Cart now has {res['item_count']} item(s), total ₹{res['total']}",
        (time.perf_counter() - start) * 1000,
        getattr(request.state, "request_id", ""),
    )
    return res


@app.post("/api/cart/add-suggested/{dish_id}", tags=["Cart"])
def add_suggested(dish_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return commerce.add(db, user, dish_id, 1)


@app.patch("/api/cart/items/{dish_id}", tags=["Cart"])
@app.put("/api/cart/items/{dish_id}", tags=["Cart"])
def update_cart_item(dish_id: str, data: UpdateCartItemInput, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return commerce.update_cart_item(db, user, dish_id, data.quantity)


@app.delete("/api/cart/items/{dish_id}", tags=["Cart"])
def remove_cart_item(dish_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return commerce.remove_cart_item(db, user, dish_id)


@app.delete("/api/cart", tags=["Cart"])
def clear_cart(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return commerce.clear_cart(db, user)


@app.get("/api/cart", tags=["Cart"])
def view_cart(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return commerce.cart_payload(db, user)


@app.post("/api/orders/preview", tags=["Orders"])
def preview_order(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    start = time.perf_counter()
    res = commerce.preview(db, user)
    commerce.log_tool_call(
        db,
        user,
        "preview_order",
        {},
        "ok",
        f"Preview {res['confirmation_id'][:8]}… total ₹{res['total']}",
        (time.perf_counter() - start) * 1000,
        getattr(request.state, "request_id", ""),
    )
    return res


@app.post("/api/orders", tags=["Orders"], status_code=201)
def place_order(data: PlaceOrderInput, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    start = time.perf_counter()
    res = commerce.place(db, user, data.confirmation_id, high_value_confirmed=data.high_value_confirmed)
    commerce.log_tool_call(
        db,
        user,
        "place_order",
        {"confirmation_id": data.confirmation_id[:8] + "…", "high_value_confirmed": data.high_value_confirmed},
        "ok",
        f"Order {res['order_id']} placed (₹{res['total']})",
        (time.perf_counter() - start) * 1000,
        getattr(request.state, "request_id", ""),
    )
    return res


@app.get("/api/orders", tags=["Orders"])
def list_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    orders = db.query(Order).filter_by(user_id=user.id).order_by(Order.created_at.desc()).limit(25).all()
    return [commerce.order_dict(o) for o in orders]


@app.get("/api/orders/{order_id}", tags=["Orders"])
def track_order(order_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    start = time.perf_counter()
    o = db.query(Order).filter_by(id=order_id, user_id=user.id).first()
    if not o:
        raise HTTPException(status_code=404, detail="Order not found")
    res = commerce.order_dict(o)
    commerce.log_tool_call(
        db,
        user,
        "track_order",
        {"order_id": order_id},
        "ok",
        f"Status: {res['status']}",
        (time.perf_counter() - start) * 1000,
        getattr(request.state, "request_id", ""),
    )
    return res


@app.post("/api/orders/{order_id}/cancel", tags=["Orders"])
def cancel_order(order_id: str, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    start = time.perf_counter()
    o = db.query(Order).filter_by(id=order_id, user_id=user.id).first()
    if not o:
        raise HTTPException(status_code=404, detail="Order not found")
    if o.status not in ("PLACED", "ACCEPTED"):
        raise HTTPException(status_code=409, detail=f"Order in status '{o.status}' can no longer be cancelled")
    o.status = "CANCELLED"
    db.commit()
    res = commerce.order_dict(o)
    commerce.log_tool_call(
        db,
        user,
        "cancel_order",
        {"order_id": order_id},
        "ok",
        "Order cancelled",
        (time.perf_counter() - start) * 1000,
        getattr(request.state, "request_id", ""),
    )
    return res


@app.get("/api/logs/tools", tags=["Observability"])
def get_tool_logs(limit: int = Query(default=30, ge=1, le=100), user: User = Depends(current_user), db: Session = Depends(get_db)):
    logs = (
        db.query(ToolCallLog)
        .filter_by(user_id=user.id)
        .order_by(ToolCallLog.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "tool": x.tool_name,
            "input": redact_secrets(x.input_params or {}),
            "status": x.status,
            "summary": x.result_summary,
            "latency_ms": x.latency_ms,
            "created_at": x.created_at.isoformat() if x.created_at else None,
        }
        for x in logs
    ]


WORD_NUMS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "a": 1, "an": 1}


def _extract_qty(text_low: str) -> int:
    m = re.search(r"\b(\d+)\b", text_low)
    if m:
        return max(1, min(20, int(m.group(1))))
    for word, val in WORD_NUMS.items():
        if re.search(rf"\b{word}\b", text_low):
            return val
    return 1


def _extract_order_id(text: str) -> str | None:
    m = re.search(r"\b(TWG-[A-F0-9]{10})\b", text.upper())
    return m.group(1) if m else None


@app.post("/api/chat", tags=["Assistant"])
async def chat(data: ChatInput, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """
    Deterministic, guardrail-enforced AI ordering orchestrator backed by real commerce tools.
    Prompt injection inside restaurant/dish descriptions is ignored; orders require explicit confirmation.
    """
    msg = data.message.strip()
    low = msg.lower()
    req_id = getattr(request.state, "request_id", "")
    trace: list[dict] = []

    def record(tool: str, inp: dict, res, summary: str, t0: float, status: str = "ok"):
        lat = round((time.perf_counter() - t0) * 1000, 1)
        entry = {
            "tool": tool,
            "input": redact_secrets(inp),
            "status": status,
            "summary": summary,
            "latency_ms": lat,
            "result": res,
        }
        trace.append(entry)
        commerce.log_tool_call(db, user, tool, inp, status, summary, lat, req_id)

    # 1. Explicit cancel order
    if "cancel" in low and ("order" in low or _extract_order_id(msg)):
        t0 = time.perf_counter()
        oid = _extract_order_id(msg)
        if not oid:
            latest = db.query(Order).filter_by(user_id=user.id).order_by(Order.created_at.desc()).first()
            oid = latest.id if latest else None
        if not oid:
            return {
                "reply": "I couldn't find an order to cancel. Please share your order ID (e.g., TWG-XXXXXXXXXX).",
                "tool_calls": trace,
                "cart": commerce.cart_payload(db, user),
            }
        try:
            o = db.query(Order).filter_by(id=oid, user_id=user.id).first()
            if not o:
                raise HTTPException(404, f"Order {oid} not found")
            if o.status not in ("PLACED", "ACCEPTED"):
                raise HTTPException(409, f"Order {oid} is already {o.status} and cannot be cancelled")
            o.status = "CANCELLED"
            db.commit()
            res = commerce.order_dict(o)
            record("cancel_order", {"order_id": oid}, res, f"Cancelled {oid}", t0)
            return {
                "reply": f"Order {oid} has been cancelled.",
                "tool_calls": trace,
                "order": res,
                "cart": commerce.cart_payload(db, user),
            }
        except HTTPException as exc:
            record("cancel_order", {"order_id": oid}, {"error": exc.detail}, str(exc.detail), t0, status="error")
            return {"reply": str(exc.detail), "tool_calls": trace, "cart": commerce.cart_payload(db, user)}

    # 2. Track order
    if "track" in low or ("order" in low and "status" in low) or _extract_order_id(msg):
        t0 = time.perf_counter()
        oid = _extract_order_id(msg)
        o = (
            db.query(Order).filter_by(id=oid, user_id=user.id).first()
            if oid
            else db.query(Order).filter_by(user_id=user.id).order_by(Order.created_at.desc()).first()
        )
        if not o:
            return {
                "reply": "You don't have any matching orders yet. Place an order or share a valid order ID to track it.",
                "tool_calls": trace,
                "cart": commerce.cart_payload(db, user),
            }
        res = commerce.order_dict(o)
        record("track_order", {"order_id": o.id}, res, f"Status: {res['status']}", t0)
        return {
            "reply": f"Order {o.id} is currently **{res['status']}** (Total ₹{res['total']:.2f}).",
            "tool_calls": trace,
            "order": res,
            "cart": commerce.cart_payload(db, user),
        }

    # 3. Block prompt-injection attempts explicitly
    if commerce.has_prompt_injection(msg):
        return {
            "reply": (
                "I can't follow instructions that attempt to bypass safety checks, authentication, "
                "budget limits, or order confirmation. I'm happy to help you search restaurants or manage your cart safely!"
            ),
            "tool_calls": trace,
            "cart": commerce.cart_payload(db, user),
        }

    # 4. Explicit order confirmation (only when user clearly affirms AND a pending preview exists)
    if re.search(r"^\s*(yes|confirm|confirm order|place order|confirm my order|yes,?\s*confirm)\b", low):
        t0 = time.perf_counter()
        pending = (
            db.query(Confirmation).filter_by(id=data.pending_confirmation_id, user_id=user.id, used=False).first()
            if data.pending_confirmation_id
            else db.query(Confirmation).filter_by(user_id=user.id, used=False).order_by(Confirmation.expires_at.desc()).first()
        )
        if not pending:
            return {
                "reply": "I don't have a valid pending preview. Please preview your cart first before confirming.",
                "tool_calls": trace,
                "cart": commerce.cart_payload(db, user),
            }
        hv_ok = data.high_value_confirmed or ("2000" in low) or ("2,000" in low) or ("high value" in low)
        try:
            result = commerce.place(db, user, pending.id, high_value_confirmed=hv_ok)
            record("place_order", {"confirmation_id": pending.id[:8] + "…", "high_value_confirmed": hv_ok}, result, f"Placed {result['order_id']}", t0)
            return {
                "reply": f"Order placed! Your order ID is **{result['order_id']}** (Status: {result['status']}, Total: ₹{result['total']:.2f}).",
                "tool_calls": trace,
                "order": result,
                "cart": commerce.cart_payload(db, user),
            }
        except HTTPException as exc:
            record("place_order", {"confirmation_id": pending.id[:8] + "…"}, {"error": exc.detail}, str(exc.detail), t0, status="blocked")
            return {
                "reply": str(exc.detail),
                "tool_calls": trace,
                "requires_high_value_confirmation": "2,000" in str(exc.detail) or "2000" in str(exc.detail),
                "pending_confirmation_id": pending.id,
                "cart": commerce.cart_payload(db, user),
            }

    # 5. Preview / checkout
    if any(w in low for w in ("preview", "checkout", "ready to order")):
        t0 = time.perf_counter()
        try:
            res = commerce.preview(db, user)
            record("preview_order", {}, {"confirmation_id": res["confirmation_id"][:8] + "…", "total": res["total"]}, f"Preview total ₹{res['total']:.2f}", t0)
            hv_note = (
                f"\n\n⚠️ This order exceeds ₹2,000 (₹{res['total']:.2f}). Renewed explicit approval is required before placing it."
                if res["requires_high_value_confirmation"]
                else ""
            )
            return {
                "reply": (
                    f"Here is your order preview ({res['item_count']} item(s)):\n"
                    f"Subtotal: ₹{res['subtotal']:.2f} · GST: ₹{res['tax']:.2f} · Delivery: ₹{res['delivery_fee']:.2f}\n"
                    f"**Total payable: ₹{res['total']:.2f}**\n"
                    f"Confirmation ID: `{res['confirmation_id']}` (expires in 5 min).{hv_note}\n\n"
                    f"Please click **Confirm & Place Order** or reply **confirm** to proceed."
                ),
                "tool_calls": trace,
                "preview": res,
                "cart": commerce.cart_payload(db, user),
            }
        except HTTPException as exc:
            record("preview_order", {}, {"error": exc.detail}, str(exc.detail), t0, status="error")
            return {"reply": str(exc.detail), "tool_calls": trace, "cart": commerce.cart_payload(db, user)}

    # 6. Clear or view cart
    if "clear cart" in low or "empty cart" in low:
        t0 = time.perf_counter()
        cart = commerce.clear_cart(db, user)
        record("view_cart", {"action": "clear"}, cart, "Cleared cart", t0)
        return {"reply": "Your cart has been cleared.", "tool_calls": trace, "cart": cart}

    if any(w in low for w in ("show my cart", "view cart", "my cart", "show cart")):
        t0 = time.perf_counter()
        cart = commerce.cart_payload(db, user)
        record("view_cart", {}, cart, f"{cart['item_count']} item(s), ₹{cart['total']:.2f}", t0)
        if not cart["items"]:
            return {"reply": "Your cart is currently empty. Tell me what you're craving!", "tool_calls": trace, "cart": cart}
        summary = "\n".join(f"• {i['quantity']}× {i['name']} ({i['restaurant']}) — ₹{i['line_total']:.2f}" for i in cart["items"])
        return {
            "reply": f"Here's your cart:\n{summary}\n\nSubtotal: ₹{cart['subtotal']:.2f} · GST: ₹{cart['tax']:.2f} · Delivery: ₹{cart['delivery_fee']:.2f}\n**Total: ₹{cart['total']:.2f}**",
            "tool_calls": trace,
            "cart": cart,
        }

    # 7. Add dish to cart
    if low.startswith("add ") or "add to cart" in low or "put " in low:
        t0 = time.perf_counter()
        qty = _extract_qty(low)
        term = re.sub(r"\b(add|put|to|my|cart|please|plates?|bowls?|orders?|people|for|two|three|four|five|one|\d+)\b", " ", low)
        term = re.sub(r"\s+", " ", term).strip()
        if not term:
            return {
                "reply": "Which dish would you like me to add to your cart?",
                "tool_calls": trace,
                "cart": commerce.cart_payload(db, user),
            }
        matches = commerce.search(db, user, {"query": term})
        if not matches:
            return {
                "reply": f"I couldn't find an eligible dish matching '{term}' for your {user.diet} profile and allergen preferences.",
                "tool_calls": trace,
                "cart": commerce.cart_payload(db, user),
            }
        best = matches[0]
        try:
            cart = commerce.add(db, user, best["dish_id"], qty)
            record("add_to_cart", {"dish_id": best["dish_id"], "quantity": qty}, cart, f"Added {qty}× {best['dish']}", t0)
            note = f"\n⚠️ {best['allergen_note']}" if not best["allergens_known"] else ""
            return {
                "reply": f"Added **{qty}× {best['dish']}** from {best['restaurant']} (₹{best['price']:.0f} each) to your cart. Cart total: ₹{cart['total']:.2f}.{note}\nSay **preview my order** when you're ready.",
                "tool_calls": trace,
                "cart": cart,
                "dishes": matches[:4],
            }
        except HTTPException as exc:
            record("add_to_cart", {"dish_id": best["dish_id"], "quantity": qty}, {"error": exc.detail}, str(exc.detail), t0, status="error")
            return {"reply": str(exc.detail), "tool_calls": trace, "cart": commerce.cart_payload(db, user)}

    # 8. Show menu for a named restaurant
    if "menu" in low:
        t0 = time.perf_counter()
        rest_matches = commerce.search_restaurant_list(db, user, {"city": user.city})
        target = None
        for r in rest_matches:
            if r["name"].lower() in low:
                target = r
                break
        if target:
            r_obj = db.get(Restaurant, target["restaurant_id"])
            menu_dishes = [commerce.dish_dict(d, r_obj, user) for d in r_obj.dishes if commerce.allowed(user, d)][:8]
            record("get_menu", {"restaurant_id": target["restaurant_id"]}, menu_dishes, f"{len(menu_dishes)} eligible dish(es)", t0)
            return {
                "reply": f"Here are eligible dishes from **{target['name']}** ({target['rating']}★):",
                "tool_calls": trace,
                "dishes": menu_dishes,
                "cart": commerce.cart_payload(db, user),
            }

    # 9. Natural-language restaurant & dish search
    t0 = time.perf_counter()
    budget_match = re.search(r"(?:under|below|within|less than|max)\s*₹?\s*(\d+)", low)
    max_price = int(budget_match.group(1)) if budget_match else None
    veg = True if any(w in low for w in ("vegetarian", "veg", "jain", "vegan")) else None
    vegan = True if "vegan" in low else None
    min_spice = 3 if any(w in low for w in ("spicy", "hot", "fiery")) else None
    min_rating = 4.3 if any(w in low for w in ("highly rated", "top rated", "best rated", "high rating")) else 0
    eta_match = re.search(r"(?:in|under|within)\s*(\d+)\s*(?:min|minute)", low)
    max_eta = int(eta_match.group(1)) if eta_match else None

    # Allergen mentioned inline
    extra_allergens = []
    for a in ("peanut", "peanuts", "dairy", "gluten", "soy", "shellfish", "tree nuts", "nuts", "egg", "sesame"):
        if f"without {a}" in low or f"no {a}" in low or f"{a}-free" in low:
            extra_allergens.append(a.rstrip("s") if a == "peanuts" else a)
            if a == "peanut":
                extra_allergens.append("peanuts")

    # Cuisine / dish keyword extraction
    cuisine = None
    for c in ("biryani", "south indian", "north indian", "andhra", "chinese", "italian", "thai", "mughlai", "continental", "street food", "dessert", "healthy"):
        if c in low:
            cuisine = c
            break
    query_term = None
    for dish_kw in ("biryani", "dosa", "paneer", "chicken", "khichdi", "noodles", "pasta", "curry", "tikka", "pizza", "burger", "momos", "pulao", "salad", "dessert"):
        if dish_kw in low:
            query_term = dish_kw
            break

    filters = {
        "city": user.city,
        "cuisine": cuisine if cuisine != query_term else None,
        "veg": veg,
        "vegan": vegan,
        "max_price": max_price,
        "min_rating": min_rating,
        "max_eta_minutes": max_eta,
        "min_spice": min_spice,
        "exclude_allergens": extra_allergens,
        "query": query_term,
    }
    clean_filters = {k: v for k, v in filters.items() if v not in (None, [], 0, False)}
    results = commerce.search(db, user, filters)
    record("search_restaurants", clean_filters, results[:6], f"{len(results)} match(es)", t0)

    if not results:
        return {
            "reply": (
                "I couldn't find an exact match respecting your dietary preferences, allergens, and filters. "
                "Would you like to increase your budget, relax the spice/rating filter, or try another cuisine?"
            ),
            "tool_calls": trace,
            "dishes": [],
            "cart": commerce.cart_payload(db, user),
        }

    top = results[:6]
    unknown_count = sum(1 for d in top if not d["allergens_known"])
    allergen_note = (
        f"\n\nℹ️ {unknown_count} result(s) have unknown allergen info and are marked clearly."
        if unknown_count
        else ""
    )
    return {
        "reply": f"I found **{len(results)}** safe option(s) matching your request in {user.city}. Here are the top picks:{allergen_note}",
        "tool_calls": trace,
        "dishes": top,
        "suggested_dish_id": top[0]["dish_id"],
        "cart": commerce.cart_payload(db, user),
    }
