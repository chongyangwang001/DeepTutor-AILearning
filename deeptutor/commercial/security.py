from __future__ import annotations
import os
from datetime import UTC, datetime, timedelta
from typing import Any
import bcrypt
from jose import JWTError, jwt

_ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def secret() -> str:
    value = os.getenv("DEEPTUTOR_COMMERCIAL_JWT_SECRET", "").strip() or os.getenv("JWT_SECRET_KEY", "").strip()
    if value:
        return value
    from .settings import get_or_create_master_key
    return get_or_create_master_key().decode("ascii")


def create_session(payload: dict[str, Any], hours: int = 12) -> str:
    body = dict(payload)
    body.update({"scope":"commercial","iat":datetime.now(UTC),"exp":datetime.now(UTC)+timedelta(hours=hours)})
    return jwt.encode(body, secret(), algorithm=_ALGORITHM)


def decode_session(token: str) -> dict[str, Any] | None:
    try:
        data = jwt.decode(token, secret(), algorithms=[_ALGORITHM])
        return data if data.get("scope") == "commercial" else None
    except JWTError:
        return None
