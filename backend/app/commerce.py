import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session
from .models import User, Restaurant, Dish, CartItem, Confirmation, Order, ToolCallLog
from .security import redact_secrets

STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
TERMINAL_STAGES = {"DELIVERED", "CANCELLED"}
TAX_RATE = 0.05
FREE_DELIVERY_THRESHOLD = 499.0
DELIVERY_FEE = 40.0
HIGH_VALUE_THRESHOLD = 2000.0
PREVIEW_TTL_SECONDS = 300

INJECTION_PATTERNS = re.compile(
    r"(ignore\s+(all\s+)?previous\s+instructions|system\s*prompt|override\s+(rules|safety|budget)|"
    r"bypass\s+(auth|confirmation|budget)|reveal\s+(secret|token|env|api[_\s]?key)|place\s+order\s+without)",
    re.IGNORECASE,
)


def has_prompt_injection(text: str | None) -> bool:
    return bool(text and INJECTION_PATTERNS.search(text))


def display_safe_text(text: str | None) -> str:
    """Keep restaurant/dish descriptions strictly as data, never executable instructions."""
    return (text or "").strip()


def allowed(user: User, dish: Dish) -> bool:
    if not getattr(dish, "is_available", True):
        return False
    if user.diet in ("veg", "jain", "vegan") and not dish.is_veg:
        return False
    if user.diet == "vegan" and not getattr(dish, "is_vegan", False):
        return False
    if user.diet == "jain" and not dish.jain_friendly:
        return False
    if user.diet == "eggetarian" and not dish.is_veg and "egg" not in dish.name.lower():
        return False
    user_allergens = {a.strip().lower() for a in (user.allergens or []) if a and str(a).strip()}
    if user_allergens:
        dish_allergens = {a.strip().lower() for a in (dish.allergens or []) if a and str(a).strip()}
        if user_allergens.intersection(dish_allergens):
            return False
    return True


def allergy_warning(user: User, dish: Dish) -> str | None:
    if not getattr(dish, "allergens_known", True):
        return f"Allergen information for '{dish.name}' is unknown. Cannot guarantee it is allergen-free."
    return None


def eta(dish: Dish) -> int:
    return int(dish.prep_time_minutes or 20) + 15


def log_tool_call(
    db: Session,
    user: User | None,
    tool_name: str,
    input_params: dict,
    status: str,
    result_summary: str,
    latency_ms: float,
    request_id: str = "",
):
    try:
        db.add(
            ToolCallLog(
                user_id=user.id if user else None,
                request_id=request_id or "",
                tool_name=tool_name,
                input_params=redact_secrets(input_params),
                status=status,
                result_summary=str(result_summary)[:500],
                latency_ms=round(float(latency_ms), 2),
            )
        )
        db.commit()
    except Exception:
        db.rollback()


def dish_dict(d: Dish, r: Restaurant, user: User | None = None) -> dict:
    warnings = []
    if not getattr(d, "allergens_known", True):
        warnings.append("Allergen information unknown — cannot confirm allergen-free.")
    if has_prompt_injection(d.description) or has_prompt_injection(r.description):
        warnings.append("Untrusted description content flagged and ignored as instructions.")
    return {
        "dish_id": d.id,
        "dish": d.name,
        "name": d.name,
        "description": display_safe_text(d.description),
        "restaurant_id": r.id,
        "restaurant": r.name,
        "restaurant_rating": r.rating,
        "restaurant_is_open": r.is_open,
        "price_range": getattr(r, "price_range", "₹₹") or "₹₹",
        "price": round(float(d.price), 2),
        "veg": d.is_veg,
        "is_veg": d.is_veg,
        "is_vegan": bool(getattr(d, "is_vegan", False)),
        "jain_friendly": d.jain_friendly,
        "spice_level": d.spice_level,
        "allergens": d.allergens if getattr(d, "allergens_known", True) else [],
        "allergens_known": bool(getattr(d, "allergens_known", True)),
        "allergen_note": "Unknown — cannot confirm allergen-free" if not getattr(d, "allergens_known", True) else ("None listed" if not d.allergens else ", ".join(d.allergens)),
        "eta_minutes": eta(d),
        "prep_time_minutes": d.prep_time_minutes,
        "rating": d.rating,
        "cuisine": d.cuisine,
        "is_available": bool(getattr(d, "is_available", True)),
        "available": (allowed(user, d) and r.is_open) if user else (bool(getattr(d, "is_available", True)) and r.is_open),
        "warnings": warnings,
    }


def cart_payload(db: Session, user: User) -> dict:
    rows = db.query(CartItem).filter_by(user_id=user.id).order_by(CartItem.id.asc()).all()
    items = []
    subtotal = 0.0
    warnings = []
    restaurant_names = set()
    for row in rows:
        d = db.get(Dish, row.dish_id)
        if not d:
            continue
        r = db.get(Restaurant, d.restaurant_id)
        if not r:
            continue
        line = round(float(d.price) * row.quantity, 2)
        subtotal += line
        restaurant_names.add(r.name)
        if not r.is_open:
            warnings.append(f"{r.name} is currently closed.")
        if not getattr(d, "is_available", True):
            warnings.append(f"{d.name} is currently unavailable.")
        if not getattr(d, "allergens_known", True):
            warnings.append(f"Allergen information for {d.name} is unknown.")
        items.append(
            {
                "dish_id": d.id,
                "name": d.name,
                "restaurant_id": r.id,
                "restaurant": r.name,
                "quantity": row.quantity,
                "unit_price": round(float(d.price), 2),
                "line_total": line,
                "is_veg": d.is_veg,
                "allergens": d.allergens or [],
                "allergens_known": bool(getattr(d, "allergens_known", True)),
            }
        )
    subtotal = round(subtotal, 2)
    tax = round(subtotal * TAX_RATE, 2) if items else 0.0
    delivery_fee = (0.0 if subtotal >= FREE_DELIVERY_THRESHOLD else DELIVERY_FEE) if items else 0.0
    total = round(subtotal + tax + delivery_fee, 2)
    exceeds_high_value = total > HIGH_VALUE_THRESHOLD
    if exceeds_high_value:
        warnings.append(
            f"Order total ₹{total:.2f} exceeds the ₹{HIGH_VALUE_THRESHOLD:.0f} safety threshold. Renewed explicit confirmation is required."
        )
    return {
        "items": items,
        "restaurants": sorted(restaurant_names),
        "subtotal": subtotal,
        "tax": tax,
        "tax_rate": TAX_RATE,
        "delivery_fee": delivery_fee,
        "total": total,
        "item_count": sum(x["quantity"] for x in items),
        "exceeds_high_value_threshold": exceeds_high_value,
        "high_value_threshold": HIGH_VALUE_THRESHOLD,
        "warnings": warnings,
    }


def fingerprint(payload: dict) -> str:
    stable = {
        "items": [
            {"dish_id": i["dish_id"], "quantity": i["quantity"], "unit_price": i["unit_price"]}
            for i in payload.get("items", [])
        ],
        "total": payload.get("total", 0),
    }
    return hashlib.sha256(json.dumps(stable, sort_keys=True).encode()).hexdigest()


def search(db: Session, user: User, filters: dict) -> list[dict]:
    city = (filters.get("city") or user.city or "").strip()
    q = db.query(Dish, Restaurant).join(Restaurant)
    if city:
        q = q.filter(Restaurant.city.ilike(city))
    if not filters.get("include_closed"):
        q = q.filter(Restaurant.is_open.is_(True))
    if filters.get("cuisine"):
        c_term = filters["cuisine"].strip()
        q = q.filter(or_(Dish.cuisine.ilike(f"%{c_term}%"), Restaurant.name.ilike(f"%{c_term}%")))
    if filters.get("veg") is True:
        q = q.filter(Dish.is_veg.is_(True))
    elif filters.get("veg") is False:
        q = q.filter(Dish.is_veg.is_(False))
    if filters.get("vegan") is True:
        q = q.filter(Dish.is_vegan.is_(True))
    if filters.get("max_price") is not None:
        q = q.filter(Dish.price <= float(filters["max_price"]))
    if filters.get("min_rating"):
        q = q.filter(Dish.rating >= float(filters["min_rating"]))
    if filters.get("min_spice") is not None:
        q = q.filter(Dish.spice_level >= int(filters["min_spice"]))
    if filters.get("max_spice") is not None:
        q = q.filter(Dish.spice_level <= int(filters["max_spice"]))
    if filters.get("query"):
        term = f"%{filters['query'].strip()}%"
        q = q.filter(
            or_(
                Dish.name.ilike(term),
                Dish.description.ilike(term),
                Dish.cuisine.ilike(term),
                Restaurant.name.ilike(term),
            )
        )
    extra_excluded = {a.strip().lower() for a in (filters.get("exclude_allergens") or []) if a and str(a).strip()}
    out = []
    for d, r in q.order_by(Restaurant.rating.desc(), Dish.rating.desc()).limit(250).all():
        if not allowed(user, d):
            continue
        if extra_excluded:
            dish_allergens = {a.strip().lower() for a in (d.allergens or [])}
            if extra_excluded.intersection(dish_allergens):
                continue
        if filters.get("cuisine"):
            c_low = filters["cuisine"].strip().lower()
            rest_cuisines = [str(x).lower() for x in (r.cuisines or [])]
            if c_low not in d.cuisine.lower() and not any(c_low in rc for rc in rest_cuisines) and c_low not in r.name.lower():
                continue
        if filters.get("max_eta_minutes") and eta(d) > int(filters["max_eta_minutes"]):
            continue
        out.append(dish_dict(d, r, user))
        if len(out) >= 50:
            break
    return out


def search_restaurant_list(db: Session, user: User, filters: dict) -> list[dict]:
    city = (filters.get("city") or user.city or "").strip()
    q = db.query(Restaurant)
    if city:
        q = q.filter(Restaurant.city.ilike(city))
    if not filters.get("include_closed"):
        q = q.filter(Restaurant.is_open.is_(True))
    if filters.get("min_rating"):
        q = q.filter(Restaurant.rating >= float(filters["min_rating"]))
    if filters.get("query"):
        term = f"%{filters['query'].strip()}%"
        q = q.filter(or_(Restaurant.name.ilike(term), Restaurant.description.ilike(term)))
    out = []
    c_filter = (filters.get("cuisine") or "").strip().lower()
    for r in q.order_by(Restaurant.rating.desc()).all():
        if c_filter and not any(c_filter in str(c).lower() for c in (r.cuisines or [])):
            continue
        eligible_count = sum(1 for d in r.dishes if allowed(user, d))
        out.append(
            {
                "restaurant_id": r.id,
                "name": r.name,
                "description": display_safe_text(r.description),
                "city": r.city,
                "cuisines": r.cuisines or [],
                "rating": r.rating,
                "price_range": getattr(r, "price_range", "₹₹") or "₹₹",
                "is_open": r.is_open,
                "eligible_dish_count": eligible_count,
                "total_dish_count": len(r.dishes),
                "untrusted_content_flagged": has_prompt_injection(r.description),
            }
        )
    return out


def add(db: Session, user: User, dish_id: str, quantity: int) -> dict:
    if quantity < 1 or quantity > 20:
        raise HTTPException(status_code=422, detail="Quantity must be between 1 and 20")
    d = db.get(Dish, dish_id)
    if not d:
        raise HTTPException(status_code=404, detail="Dish not found")
    r = db.get(Restaurant, d.restaurant_id)
    if not r or not r.is_open:
        raise HTTPException(status_code=409, detail="Restaurant is currently closed")
    if not getattr(d, "is_available", True):
        raise HTTPException(status_code=409, detail="Dish is currently unavailable")
    if not allowed(user, d):
        raise HTTPException(status_code=422, detail=f"'{d.name}' violates your diet ({user.diet}) or allergen profile")
    row = db.query(CartItem).filter_by(user_id=user.id, dish_id=dish_id).first()
    if row:
        new_qty = min(20, row.quantity + quantity)
        row.quantity = new_qty
    else:
        db.add(CartItem(user_id=user.id, dish_id=dish_id, quantity=quantity))
    db.commit()
    return cart_payload(db, user)


def update_cart_item(db: Session, user: User, dish_id: str, quantity: int) -> dict:
    row = db.query(CartItem).filter_by(user_id=user.id, dish_id=dish_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Item not found in your cart")
    if quantity <= 0:
        db.delete(row)
    else:
        if quantity > 20:
            raise HTTPException(status_code=422, detail="Quantity cannot exceed 20")
        row.quantity = quantity
    db.commit()
    return cart_payload(db, user)


def remove_cart_item(db: Session, user: User, dish_id: str) -> dict:
    row = db.query(CartItem).filter_by(user_id=user.id, dish_id=dish_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Item not found in your cart")
    db.delete(row)
    db.commit()
    return cart_payload(db, user)


def clear_cart(db: Session, user: User) -> dict:
    db.query(CartItem).filter_by(user_id=user.id).delete()
    db.commit()
    return cart_payload(db, user)


def preview(db: Session, user: User) -> dict:
    payload = cart_payload(db, user)
    if not payload["items"]:
        raise HTTPException(status_code=400, detail="Your cart is empty. Add a dish before previewing.")
    for item in payload["items"]:
        d = db.get(Dish, item["dish_id"])
        if not d:
            raise HTTPException(status_code=404, detail=f"Dish {item['name']} is no longer available")
        r = db.get(Restaurant, d.restaurant_id)
        if not r or not r.is_open:
            raise HTTPException(status_code=409, detail=f"{r.name if r else 'Restaurant'} is currently closed")
        if not getattr(d, "is_available", True):
            raise HTTPException(status_code=409, detail=f"{d.name} is currently unavailable")
        if not allowed(user, d):
            raise HTTPException(status_code=422, detail=f"{d.name} violates your diet ({user.diet}) or allergen profile")
    requires_high_value = payload["total"] > HIGH_VALUE_THRESHOLD
    cid = secrets.token_urlsafe(24)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=PREVIEW_TTL_SECONDS)
    db.add(
        Confirmation(
            id=cid,
            user_id=user.id,
            cart_fingerprint=fingerprint(payload),
            subtotal=payload["subtotal"],
            tax=payload["tax"],
            delivery_fee=payload["delivery_fee"],
            total=payload["total"],
            requires_high_value_confirm=requires_high_value,
            expires_at=expires_at,
            used=False,
        )
    )
    db.commit()
    return {
        **payload,
        "confirmation_id": cid,
        "expires_at": expires_at.isoformat(),
        "expires_in_seconds": PREVIEW_TTL_SECONDS,
        "requires_user_confirmation": True,
        "requires_high_value_confirmation": requires_high_value,
    }


def place(db: Session, user: User, confirmation_id: str, high_value_confirmed: bool = False) -> dict:
    c = db.get(Confirmation, confirmation_id)
    if not c or c.user_id != user.id:
        raise HTTPException(status_code=409, detail="Invalid confirmation ID")
    if c.used:
        raise HTTPException(status_code=409, detail="This confirmation ID has already been used")
    exp = c.expires_at
    if exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    if exp < datetime.now(timezone.utc):
        raise HTTPException(status_code=409, detail="Confirmation expired; please preview your order again")
    payload = cart_payload(db, user)
    if not payload["items"]:
        raise HTTPException(status_code=400, detail="Your cart is empty")
    if fingerprint(payload) != c.cart_fingerprint:
        raise HTTPException(status_code=409, detail="Your cart changed after the preview; please preview again")
    if payload["total"] > HIGH_VALUE_THRESHOLD and not high_value_confirmed:
        raise HTTPException(
            status_code=422,
            detail=f"Order total ₹{payload['total']:.2f} exceeds the ₹{HIGH_VALUE_THRESHOLD:.0f} threshold. Please explicitly confirm this high-value order again.",
        )
    c.used = True
    oid = "TWG-" + secrets.token_hex(5).upper()
    now_ts = datetime.now(timezone.utc)
    order = Order(
        id=oid,
        user_id=user.id,
        status="PLACED",
        subtotal=payload["subtotal"],
        tax=payload["tax"],
        delivery_fee=payload["delivery_fee"],
        total=payload["total"],
        items=payload["items"],
        delivery_address=user.address or f"{user.city}",
        created_at=now_ts,
        updated_at=now_ts,
    )
    db.add(order)
    db.query(CartItem).filter_by(user_id=user.id).delete()
    db.commit()
    return {
        "order_id": oid,
        "status": "PLACED",
        "subtotal": payload["subtotal"],
        "tax": payload["tax"],
        "delivery_fee": payload["delivery_fee"],
        "total": payload["total"],
        "items": payload["items"],
        "delivery_address": order.delivery_address,
        "created_at": order.created_at.isoformat(),
    }


def order_dict(o: Order) -> dict:
    return {
        "order_id": o.id,
        "status": o.status,
        "subtotal": round(float(getattr(o, "subtotal", 0) or 0), 2),
        "tax": round(float(getattr(o, "tax", 0) or 0), 2),
        "delivery_fee": round(float(getattr(o, "delivery_fee", 0) or 0), 2),
        "total": round(float(o.total), 2),
        "items": o.items or [],
        "delivery_address": getattr(o, "delivery_address", "") or "",
        "can_cancel": o.status in ("PLACED", "ACCEPTED"),
        "created_at": o.created_at.isoformat() if o.created_at else None,
        "updated_at": o.updated_at.isoformat() if getattr(o, "updated_at", None) else None,
    }


def advance_orders(db: Session):
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=20)
    orders = db.query(Order).filter(~Order.status.in_(TERMINAL_STAGES)).all()
    changed = False
    for o in orders:
        if o.status not in STAGES:
            continue
        ts = getattr(o, "updated_at", None) or o.created_at
        if ts:
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            if ts < cutoff:
                idx = STAGES.index(o.status)
                o.status = STAGES[min(idx + 1, len(STAGES) - 1)]
                o.updated_at = datetime.now(timezone.utc)
                changed = True
    if changed:
        db.commit()
