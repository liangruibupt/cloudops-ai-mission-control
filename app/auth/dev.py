import hashlib
import hmac
import re
import time

from app.core.config import Settings, get_settings

_TOKEN_PATTERN = re.compile(r"([1-9][0-9]{0,18})\.([0-9]{1,12})\.([0-9a-f]{64})\Z")


def _secret(settings: Settings) -> bytes:
    if (settings.app_env or "").lower() not in {"dev", "development"}:
        raise ValueError("Dev authentication requires APP_ENV=dev or development")
    if not settings.dev_auth_secret:
        raise ValueError("DEV_AUTH_SECRET must be configured")
    return settings.dev_auth_secret.encode("utf-8")


def mint_dev_token(
    user_id: int, *, expires_in: int = 3600, settings: Settings | None = None
) -> str:
    secret = _secret(settings or get_settings())
    if type(user_id) is not int or not 0 < user_id < 10**19:
        raise ValueError("Invalid user ID")
    if type(expires_in) is not int or not 0 < expires_in <= 86400:
        raise ValueError("Token lifetime must be between 1 and 86400 seconds")
    payload = f"{user_id}.{int(time.time()) + expires_in}"
    signature = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verify_dev_token(token: str, settings: Settings) -> int:
    secret = _secret(settings)
    match = _TOKEN_PATTERN.fullmatch(token)
    if match is None:
        raise ValueError("Invalid token")
    user_id, expires_at, signature = match.groups()
    payload = f"{user_id}.{expires_at}"
    expected = hmac.new(secret, payload.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected) or int(expires_at) <= time.time():
        raise ValueError("Invalid or expired token")
    return int(user_id)
