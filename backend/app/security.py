import secrets
from fastapi import Depends, HTTPException, Header
from sqlalchemy.orm import Session
from .db import get_db
from .models import User

def create_token(): return secrets.token_urlsafe(36)

def current_user(authorization: str | None = Header(default=None), db: Session = Depends(get_db)) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token")
    token = authorization.split(" ", 1)[1].strip()
    user = db.query(User).filter(User.token == token).first()
    if not user: raise HTTPException(401, "Invalid bearer token")
    return user
