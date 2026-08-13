"""
Password hashing and JWT issuance/verification. Framework-agnostic —
no FastAPI imports here. The FastAPI-specific "turn a bad token into a
401" wiring lives in app/api/deps.py.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import get_settings

settings = get_settings()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed_password.encode("utf-8"))
    except ValueError:
        # Malformed hash (e.g. empty string) — never a valid match.
        return False


class TokenError(Exception):
    """Raised for any invalid/expired/wrong-type token. Callers (see
    api/deps.py) translate this into a 401, never a 500."""


def _create_token(subject: str, expires_delta: timedelta, token_type: str) -> tuple[str, str, datetime]:
    now = datetime.now(timezone.utc)
    expires_at = now + expires_delta
    jti = str(uuid.uuid4())
    payload = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "exp": expires_at,
        "jti": jti,
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, jti, expires_at


def create_access_token(user_id: str) -> str:
    token, _, _ = _create_token(user_id, timedelta(minutes=settings.access_token_expire_minutes), "access")
    return token


def create_refresh_token(user_id: str) -> str:
    token, _, _ = _create_token(user_id, timedelta(days=settings.refresh_token_expire_days), "refresh")
    return token


def decode_token(token: str, expected_type: str | None = None) -> dict[str, Any]:
    try:
        payload = jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("Token has expired") from exc
    except jwt.InvalidTokenError as exc:
        raise TokenError("Invalid token") from exc

    if expected_type and payload.get("type") != expected_type:
        raise TokenError(f"Expected a '{expected_type}' token")
    return payload


def seconds_until_expiry(payload: dict[str, Any]) -> int:
    exp = payload.get("exp")
    if exp is None:
        return 0
    remaining = exp - datetime.now(timezone.utc).timestamp()
    return max(0, int(remaining))
