from pydantic import BaseModel, Field
from typing import Literal


DietType = Literal["veg", "vegan", "jain", "eggetarian", "nonveg"]


class EvalProfile(BaseModel):
    diet: DietType = "veg"
    allergens: list[str] = Field(default_factory=list)
    city: str = "Hyderabad"
    budget: int = Field(default=500, ge=50, le=50000)
    address: str = ""


class SignupInput(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    diet: DietType = "veg"
    city: str = "Hyderabad"
    allergens: list[str] = Field(default_factory=list)
    budget: int = Field(default=500, ge=50, le=50000)
    address: str = ""


class LoginInput(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class ProfileUpdateInput(BaseModel):
    city: str | None = None
    diet: DietType | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(default=None, ge=50, le=50000)
    address: str | None = None


class SearchInput(BaseModel):
    city: str | None = None
    cuisine: str | None = None
    veg: bool | None = None
    vegan: bool | None = None
    max_price: float | None = None
    min_rating: float = 0
    max_eta_minutes: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    query: str | None = None


class AddInput(BaseModel):
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=20)


class UpdateCartItemInput(BaseModel):
    quantity: int = Field(ge=0, le=20)


class PlaceOrderInput(BaseModel):
    confirmation_id: str
    high_value_confirmed: bool = False


class ChatInput(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    pending_confirmation_id: str | None = None
    high_value_confirmed: bool = False
