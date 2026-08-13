"""
Logout/revocation foundation (BACKEND_ARCHITECTURE.md §2, §14). Access
tokens are stateless JWTs — revoking one before its natural expiry
requires *some* server-side record that it's no longer valid. Rather
than add a Postgres table for this (it's auth-mechanism plumbing, not
one of the ten domain entities BACKEND_ARCHITECTURE.md §5 approved),
this uses Redis — already in the stack for Celery — keyed by the
token's `jti`, TTL'd to the token's own remaining lifetime so entries
expire themselves.

Falls back to an in-process set if Redis is unreachable, so
login/logout/auth still work end-to-end in local dev without Redis
running (this sandboxed environment has no Redis available — see
BACKEND/README.md). The in-memory fallback does NOT survive a process
restart or work across multiple workers — it exists so this phase's
auth flow is fully testable without standing up the whole stack, not as
a production revocation strategy.
"""

import time

from app.core.config import get_settings

settings = get_settings()

_memory_store: dict[str, float] = {}
_redis_client = None


def _get_redis():
    global _redis_client
    if _redis_client is None:
        import redis

        _redis_client = redis.from_url(settings.redis_url, socket_connect_timeout=1, socket_timeout=1)
    return _redis_client


def revoke(jti: str, ttl_seconds: int) -> None:
    if ttl_seconds <= 0:
        return
    try:
        _get_redis().setex(f"revoked:{jti}", ttl_seconds, "1")
    except Exception:
        _memory_store[jti] = time.time() + ttl_seconds


def is_revoked(jti: str) -> bool:
    try:
        return bool(_get_redis().exists(f"revoked:{jti}"))
    except Exception:
        expiry = _memory_store.get(jti)
        if expiry is None:
            return False
        if expiry < time.time():
            _memory_store.pop(jti, None)
            return False
        return True
