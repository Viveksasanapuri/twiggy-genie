from pydantic import BaseModel, Field
from typing import Literal

class EvalProfile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = []
    city: str
    budget: int = 500

class SearchInput(BaseModel):
    city: str | None = None
    cuisine: str | None = None
    veg: bool | None = None
    max_price: float | None = None
    min_rating: float = 0
    max_eta_minutes: int | None = None
    query: str | None = None

class AddInput(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=20)

class ChatInput(BaseModel):
    message: str
