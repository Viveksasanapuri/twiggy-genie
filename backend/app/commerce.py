import hashlib, json, secrets
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import or_
from .models import User, Restaurant, Dish, CartItem, Confirmation, Order

STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]

def allowed(user: User, dish: Dish):
    if user.diet in ("veg", "jain") and not dish.is_veg: return False
    if user.diet == "jain" and not dish.jain_friendly: return False
    if user.diet == "eggetarian" and not dish.is_veg and "egg" not in dish.name.lower(): return False
    allergens = {a.strip().lower() for a in (user.allergens or [])}
    if allergens.intersection({a.lower() for a in (dish.allergens or [])}): return False
    return True

def eta(dish: Dish): return dish.prep_time_minutes + 15

def cart_payload(db: Session, user: User):
    rows = db.query(CartItem).filter_by(user_id=user.id).all(); items=[]; total=0
    for row in rows:
        d=db.get(Dish,row.dish_id); r=db.get(Restaurant,d.restaurant_id)
        line=round(d.price*row.quantity,2); total+=line
        items.append({"dish_id":d.id,"name":d.name,"restaurant_id":r.id,"restaurant":r.name,"quantity":row.quantity,"unit_price":d.price,"line_total":line})
    return {"items":items,"total":round(total,2),"item_count":sum(x["quantity"] for x in items)}

def fingerprint(payload): return hashlib.sha256(json.dumps(payload,sort_keys=True).encode()).hexdigest()

def search(db: Session, user: User, filters: dict):
    q=db.query(Dish,Restaurant).join(Restaurant).filter(Restaurant.city.ilike(filters.get("city") or user.city), Restaurant.is_open.is_(True))
    if filters.get("cuisine"): q=q.filter(or_(Dish.cuisine.ilike(f"%{filters['cuisine']}%"), Restaurant.cuisines.contains([filters['cuisine']])))
    if filters.get("veg") is not None: q=q.filter(Dish.is_veg.is_(filters["veg"]))
    if filters.get("max_price") is not None: q=q.filter(Dish.price<=filters["max_price"])
    if filters.get("min_rating"): q=q.filter(Dish.rating>=filters["min_rating"])
    if filters.get("query"):
        term=f"%{filters['query']}%"; q=q.filter(or_(Dish.name.ilike(term),Dish.description.ilike(term),Restaurant.name.ilike(term)))
    out=[]
    for d,r in q.limit(100).all():
        if not allowed(user,d): continue
        if filters.get("max_eta_minutes") and eta(d)>filters["max_eta_minutes"]: continue
        out.append({"dish_id":d.id,"dish":d.name,"restaurant_id":r.id,"restaurant":r.name,"price":d.price,"veg":d.is_veg,"jain_friendly":d.jain_friendly,"spice_level":d.spice_level,"allergens":d.allergens,"eta_minutes":eta(d),"rating":d.rating,"cuisine":d.cuisine})
    return out

def add(db: Session,user: User,dish_id: str,quantity: int):
    d=db.get(Dish,dish_id)
    if not d: raise HTTPException(404,"Dish not found")
    r=db.get(Restaurant,d.restaurant_id)
    if not r.is_open: raise HTTPException(409,"Restaurant is closed")
    if not allowed(user,d): raise HTTPException(422,"Dish violates your diet or allergen profile")
    row=db.query(CartItem).filter_by(user_id=user.id,dish_id=dish_id).first()
    if row: row.quantity+=quantity
    else: db.add(CartItem(user_id=user.id,dish_id=dish_id,quantity=quantity))
    db.commit(); return cart_payload(db,user)

def preview(db: Session,user: User):
    payload=cart_payload(db,user)
    if not payload["items"]: raise HTTPException(400,"Cart is empty")
    for item in payload["items"]:
        d=db.get(Dish,item["dish_id"]); r=db.get(Restaurant,d.restaurant_id)
        if not r.is_open: raise HTTPException(409,f"{r.name} is closed")
        if not allowed(user,d): raise HTTPException(422,"Cart violates your diet or allergen profile")
    if payload["total"]>2000: raise HTTPException(422,"Cart exceeds ₹2,000. Reduce the cart before proceeding.")
    cid=secrets.token_urlsafe(24)
    db.add(Confirmation(id=cid,user_id=user.id,cart_fingerprint=fingerprint(payload),expires_at=datetime.now(timezone.utc)+timedelta(minutes=5)))
    db.commit()
    return {**payload,"confirmation_id":cid,"expires_in_seconds":300,"requires_user_confirmation":True}

def place(db: Session,user: User,confirmation_id: str):
    c=db.get(Confirmation,confirmation_id)
    if not c or c.user_id!=user.id or c.used: raise HTTPException(409,"Invalid or already used confirmation id")
    exp=c.expires_at
    if exp.tzinfo is None: exp=exp.replace(tzinfo=timezone.utc)
    if exp<datetime.now(timezone.utc): raise HTTPException(409,"Confirmation expired; preview the cart again")
    payload=cart_payload(db,user)
    if fingerprint(payload)!=c.cart_fingerprint: raise HTTPException(409,"Cart changed; preview again")
    c.used=True
    oid="TWG-"+secrets.token_hex(5).upper()
    db.add(Order(id=oid,user_id=user.id,status="PLACED",total=payload["total"],items=payload["items"]))
    db.query(CartItem).filter_by(user_id=user.id).delete(); db.commit()
    return {"order_id":oid,"status":"PLACED","total":payload["total"]}

def advance_orders(db: Session):
    cutoff=datetime.now(timezone.utc)-timedelta(seconds=15)
    orders=db.query(Order).filter(Order.status!="DELIVERED").all()
    for o in orders:
        if o.created_at and o.created_at.replace(tzinfo=timezone.utc)<cutoff:
            i=STAGES.index(o.status); o.status=STAGES[min(i+1,len(STAGES)-1)]
    db.commit()
