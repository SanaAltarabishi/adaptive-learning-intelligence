import logging
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import Settings, get_settings
from app.core.errors import UnauthorizedError

log = logging.getLogger(__name__)
_bearer = HTTPBearer(auto_error=False)
# A token without expiry or subject is never acceptable, whatever its signature says.
_REQUIRED = {"require": ["exp", "sub"]}


@dataclass(frozen=True)
class CurrentUser:
    """Every signed-in user is equal: there are no roles. What a user may touch is decided
    by ownership (courses.owner_id), see app.core.access."""

    id: str
    email: str | None = None


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    # keys are cached for an hour (default 5 min): every refresh is a network round trip
    return jwt.PyJWKClient(url, cache_jwk_set=True, lifespan=3600)


def warm_auth() -> None:
    """Fetch the signing keys at startup so the first sign-in does not pay for the download
    (seen in logs: the first /auth/me took ~6 s, every later one 12 ms). Blocking."""
    s = get_settings()
    if s.supabase_jwt_secret or not s.supabase_url:
        return
    try:
        _jwks_client(f"{s.supabase_url}/auth/v1/.well-known/jwks.json").get_signing_keys()
    except Exception:  # noqa: BLE001 - never block startup; keys are fetched on first use instead
        log.warning("could not pre-fetch the JWT signing keys", exc_info=True)


def _decode(token: str, s: Settings) -> dict:
    try:
        if s.supabase_jwt_secret:
            return jwt.decode(token, s.supabase_jwt_secret, algorithms=["HS256"],
                              audience="authenticated", options=_REQUIRED)
        jwks = _jwks_client(f"{s.supabase_url}/auth/v1/.well-known/jwks.json")
        key = jwks.get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["RS256", "ES256"], audience="authenticated",
                          options=_REQUIRED)
    except jwt.PyJWTError as exc:
        log.warning("JWT rejected: %s", exc)
        raise UnauthorizedError("Invalid or expired token") from exc


def current_user(
    cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
    s: Settings = Depends(get_settings),
) -> CurrentUser:
    if cred is None:
        raise UnauthorizedError("Missing bearer token")
    claims = _decode(cred.credentials, s)
    if not claims.get("sub"):
        raise UnauthorizedError("Invalid or expired token")
    return CurrentUser(id=claims["sub"], email=claims.get("email"))


