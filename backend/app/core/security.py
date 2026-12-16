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


@dataclass(frozen=True)
class CurrentUser:
    """Every signed-in user is equal: there are no roles. What a user may touch is decided
    by ownership (courses.owner_id), see app.core.access."""

    id: str
    email: str | None = None


@lru_cache
def _jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url)


def _decode(token: str, s: Settings) -> dict:
    try:
        if s.supabase_jwt_secret:
            return jwt.decode(token, s.supabase_jwt_secret, algorithms=["HS256"],
                              audience="authenticated")
        jwks = _jwks_client(f"{s.supabase_url}/auth/v1/.well-known/jwks.json")
        key = jwks.get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["RS256", "ES256"], audience="authenticated")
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
    return CurrentUser(id=claims["sub"], email=claims.get("email"))
