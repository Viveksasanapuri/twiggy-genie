from datetime import datetime, timezone
from sqlalchemy import String, Integer, Float, Boolean, DateTime, ForeignKey, Text, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base

def now(): return datetime.now(timezone.utc)

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    token: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    city: Mapped[str] = mapped_column(String(100), default="Hyderabad")
    diet: Mapped[str] = mapped_column(String(20), default="veg")
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    budget: Mapped[int] = mapped_column(Integer, default=500)
    address: Mapped[str] = mapped_column(String(500), default="")

class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    city: Mapped[str] = mapped_column(String(100), index=True)
    cuisines: Mapped[list] = mapped_column(JSON, default=list)
    rating: Mapped[float] = mapped_column(Float, default=4.0)
    is_open: Mapped[bool] = mapped_column(Boolean, default=True)
    latitude: Mapped[float] = mapped_column(Float, default=17.385)
    longitude: Mapped[float] = mapped_column(Float, default=78.4867)
    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant", cascade="all, delete-orphan")

class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    cuisine: Mapped[str] = mapped_column(String(100), default="Indian")
    is_veg: Mapped[bool] = mapped_column(Boolean, default=True)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, default=False)
    spice_level: Mapped[int] = mapped_column(Integer, default=1)
    allergens: Mapped[list] = mapped_column(JSON, default=list)
    price: Mapped[float] = mapped_column(Float)
    prep_time_minutes: Mapped[int] = mapped_column(Integer, default=20)
    rating: Mapped[float] = mapped_column(Float, default=4.0)
    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")

class CartItem(Base):
    __tablename__ = "cart_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)

class Confirmation(Base):
    __tablename__ = "confirmations"
    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    cart_fingerprint: Mapped[str] = mapped_column(String(128))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used: Mapped[bool] = mapped_column(Boolean, default=False)

class Order(Base):
    __tablename__ = "orders"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(40), default="PLACED")
    total: Mapped[float] = mapped_column(Float)
    items: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
