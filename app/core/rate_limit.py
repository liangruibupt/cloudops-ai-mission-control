from functools import lru_cache

import redis
from fastapi import HTTPException

from app.core.config import Settings

_SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return {count, redis.call('TTL', KEYS[1])}
"""


@lru_cache(maxsize=8)
def redis_client(url: str):
    return redis.Redis.from_url(url, socket_timeout=2, socket_connect_timeout=2)


def enforce_rate_limit(settings: Settings, tenant_id: int, user_id: int) -> None:
    if not settings.redis_url:
        if (settings.app_env or "").lower() not in {"dev", "development", ""}:
            raise HTTPException(status_code=503, detail="Rate limiting unavailable")
        return
    try:
        count, ttl = redis_client(settings.redis_url).eval(
            _SCRIPT, 1, f"rate:{tenant_id}:{user_id}", settings.rate_limit_window
        )
    except redis.RedisError:
        raise HTTPException(status_code=503, detail="Rate limiting unavailable") from None
    if count > settings.rate_limit:
        raise HTTPException(
            status_code=429, detail="Rate limit exceeded", headers={"Retry-After": str(max(1, ttl))}
        )
