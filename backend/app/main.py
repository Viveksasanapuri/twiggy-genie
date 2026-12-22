import asyncio, re, hashlib, secrets, hmac, base64
from contextlib import asynccontextmanager
from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from .db import Base, engine, get_db, SessionLocal
from .models import User, Restaurant, Dish, CartItem, Order, Confirmation
from datetime import datetime, timezone
from fastapi.middleware.cors import CORSMiddleware

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://twiggy-genie-frontend.vercel.app",
        "https://twiggy-genie-frontend-7obce6ag3-personal-8f27.vercel.app",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def hash_password(password: str) -> str:
    salt=secrets.token_bytes(16); digest=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,310000)
    return base64.urlsafe_b64encode(salt).decode()+"$"+base64.urlsafe_b64encode(digest).decode()

def verify_password(password: str, encoded: str) -> bool:
    try:
        salt_s,digest_s=encoded.split("$",1); salt=base64.urlsafe_b64decode(salt_s); expected=base64.urlsafe_b64decode(digest_s)
        actual=hashlib.pbkdf2_hmac("sha256",password.encode(),salt,310000)
        return hmac.compare_digest(actual,expected)
    except Exception: return False
from .schemas import EvalProfile, SearchInput, AddInput, ChatInput
from .security import create_token, current_user
from . import commerce

@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(bind=engine)
    yield

app=FastAPI(title="Twiggy Commerce API",version="0.1.0",lifespan=lifespan)
app.add_middleware(CORSMiddleware,allow_origins=["http://localhost:5173"],allow_credentials=True,allow_methods=["*"],allow_headers=["*"])

@app.get("/health")
def health(): return {"status":"ok"}

@app.post("/api/eval/token")
def eval_token(profile: EvalProfile, db: Session=Depends(get_db)):
    user=User(token=create_token(),diet=profile.diet,allergens=profile.allergens,city=profile.city,budget=profile.budget)
    db.add(user); db.commit(); db.refresh(user)
    return {"token":user.token}

@app.post("/api/auth/signup")
def signup(data: dict, db: Session=Depends(get_db)):
    email=str(data.get("email","")).strip().lower(); password=str(data.get("password",""))
    if not email or len(password)<8: raise HTTPException(422,"Email and password (8+ characters) are required")
    if db.query(User).filter_by(email=email).first(): raise HTTPException(409,"Email already registered")
    user=User(email=email,password_hash=hash_password(password),token=create_token(),diet=data.get("diet","veg"),city=data.get("city","Hyderabad"),allergens=data.get("allergens",[]),budget=data.get("budget",500),address=data.get("address",""))
    db.add(user); db.commit(); return {"token":user.token}

@app.post("/api/auth/login")
def login(data: dict, db: Session=Depends(get_db)):
    email=str(data.get("email"," ")).strip().lower(); user=db.query(User).filter_by(email=email).first()
    if not user or not user.password_hash or not verify_password(str(data.get("password","")),user.password_hash): raise HTTPException(401,"Invalid email or password")
    user.token=create_token(); db.commit(); return {"token":user.token}

@app.get("/api/profile")
def profile(user: User=Depends(current_user)):
    return {"city":user.city,"diet":user.diet,"allergens":user.allergens,"budget":user.budget,"address":user.address}

@app.put("/api/profile")
def update_profile(data: dict, user: User=Depends(current_user), db: Session=Depends(get_db)):
    for key in ("city","diet","allergens","budget","address"):
        if key in data: setattr(user,key,data[key])
    if user.diet not in ("veg","jain","eggetarian","nonveg"): raise HTTPException(422,"Invalid diet")
    db.commit(); return profile(user)

@app.get("/api/restaurants/search")
def search_restaurants(city: str|None=None,cuisine: str|None=None,veg: bool|None=None,max_price: float|None=None,min_rating: float=0,max_eta_minutes: int|None=None,query: str|None=None,user: User=Depends(current_user),db: Session=Depends(get_db)):
    return commerce.search(db,user,locals() | {})

@app.get("/api/restaurants/{restaurant_id}/menu")
def get_menu(restaurant_id: str,user: User=Depends(current_user),db: Session=Depends(get_db)):
    r=db.get(Restaurant,restaurant_id)
    if not r or r.city.lower()!=user.city.lower(): raise HTTPException(404,"Restaurant not found")
    return {"restaurant_id":r.id,"name":r.name,"is_open":r.is_open,"cuisines":r.cuisines,"dishes":[{"dish_id":d.id,"name":d.name,"description":d.description,"price":d.price,"is_veg":d.is_veg,"jain_friendly":d.jain_friendly,"spice_level":d.spice_level,"allergens":d.allergens,"prep_time_minutes":d.prep_time_minutes,"rating":d.rating,"available":commerce.allowed(user,d)} for d in r.dishes]}

@app.post("/api/cart/items")
def add_to_cart(data: AddInput,user: User=Depends(current_user),db: Session=Depends(get_db)):
    return commerce.add(db,user,data.dish_id,data.quantity)

@app.get("/api/cart")
def view_cart(user: User=Depends(current_user),db: Session=Depends(get_db)): return commerce.cart_payload(db,user)

@app.post("/api/orders/preview")
def preview_order(user: User=Depends(current_user),db: Session=Depends(get_db)): return commerce.preview(db,user)

@app.post("/api/orders")
def place_order(data: dict,user: User=Depends(current_user),db: Session=Depends(get_db)):
    cid=data.get("confirmation_id")
    if not cid: raise HTTPException(422,"confirmation_id is required")
    return commerce.place(db,user,cid)

@app.get("/api/orders/{order_id}")
def track_order(order_id: str,user: User=Depends(current_user),db: Session=Depends(get_db)):
    o=db.query(Order).filter_by(id=order_id,user_id=user.id).first()
    if not o: raise HTTPException(404,"Order not found")
    return {"order_id":o.id,"status":o.status,"total":o.total,"items":o.items}

@app.post("/api/orders/{order_id}/cancel")
def cancel_order(order_id: str,user: User=Depends(current_user),db: Session=Depends(get_db)):
    o=db.query(Order).filter_by(id=order_id,user_id=user.id).first()
    if not o: raise HTTPException(404,"Order not found")
    if o.status not in ("PLACED","ACCEPTED"): raise HTTPException(409,"Order can no longer be cancelled")
    o.status="CANCELLED"; db.commit(); return {"order_id":o.id,"status":o.status}

@app.post("/api/chat")
async def chat(data: ChatInput,user: User=Depends(current_user),db: Session=Depends(get_db)):
    """Safe deterministic demo flow. Swap parser for a model tool-calling loop; keep tools/guardrails server-side."""
    msg=data.message.strip(); low=msg.lower(); trace=[]
    # Only an explicit affirmative after a preview places the order. The client must preserve pending confirmation.
    if re.search(r"\b(yes|confirm|place order)\b",low):
        pending=db.query(Confirmation).filter_by(user_id=user.id,used=False).order_by(Confirmation.expires_at.desc()).first()
        if not pending: return {"reply":"I don't have a valid pending preview. Please preview the cart again.","tool_calls":[],"cart":commerce.cart_payload(db,user)}
        result=commerce.place(db,user,pending.id)
        return {"reply":f"Order placed successfully! Order {result['order_id']} is {result['status']}.","tool_calls":[{"tool":"place_order","result":result}],"cart":commerce.cart_payload(db,user)}
    if "preview" in low or "checkout" in low:
        result=commerce.preview(db,user)
        return {"reply":f"Here is your cart preview: {result['item_count']} item(s), total ₹{result['total']}. Confirmation ID {result['confirmation_id']} (valid for 5 minutes). Do you want me to place this order?", "tool_calls":[{"tool":"preview_order","result":result}],"cart":commerce.cart_payload(db,user)}
    if any(w in low for w in ("cart","show my cart","view cart")):
        cart=commerce.cart_payload(db,user); trace.append({"tool":"view_cart","result":cart})
        return {"reply":f"Your cart has {cart['item_count']} item(s), total ₹{cart['total']:.0f}.","tool_calls":trace,"cart":cart}
    # Minimal search intent parser: query term and optional budget / veg / spice.
    budget_match=re.search(r"(?:under|below|within)\s*₹?\s*(\d+)",low)
    budget=min(int(budget_match.group(1)),user.budget) if budget_match else user.budget
    veg=True if any(w in low for w in ("vegetarian","veg","jain")) else None
    spicy=3 if "spicy" in low else None
    filters={"city":user.city,"max_price":budget,"veg":veg,"query":None,"cuisine":None,"min_rating":0,"max_eta_minutes":30 if "30 minute" in low or "30 min" in low else None}
    results=commerce.search(db,user,filters)
    if not results:
        return {"reply":"I couldn't find a dish matching those constraints. Would you like to relax the delivery-time or budget limit?","tool_calls":[{"tool":"search_restaurants","input":filters,"result":[]}],"cart":commerce.cart_payload(db,user)}
    if spicy: results=[x for x in results if x["spice_level"]>=spicy]
    if not results: return {"reply":"No sufficiently spicy option matched. Would you like a medium-spice option?","tool_calls":[],"cart":commerce.cart_payload(db,user)}
    best=results[0]
    return {"reply":f"I found {best['dish']} at {best['restaurant']} for ₹{best['price']:.0f} (estimated {best['eta_minutes']} min). Say ‘add {best['dish']}’ to add it; I'll show a cart preview before any order.","tool_calls":[{"tool":"search_restaurants","input":filters,"result":results[:5]}],"suggested_dish_id":best["dish_id"],"cart":commerce.cart_payload(db,user)}

@app.post("/api/cart/add-suggested/{dish_id}")
def add_suggested(dish_id: str, user: User=Depends(current_user),db: Session=Depends(get_db)):
    return commerce.add(db,user,dish_id,1)

async def simulator():
    while True:
        await asyncio.sleep(10)
        db=SessionLocal()
        try: commerce.advance_orders(db)
        finally: db.close()

@app.on_event("startup")
async def start_simulator():
    asyncio.create_task(simulator())
