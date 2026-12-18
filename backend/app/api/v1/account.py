"""account (merged module).

"""
from app.core.security import (CurrentUser, current_user)
from fastapi import (APIRouter, Depends)


# ==================== auth ====================
auth_router = APIRouter(tags=["auth"])


@auth_router.get("/auth/me")
def me(user: CurrentUser = Depends(current_user)) -> dict[str, str | None]:
    """Who the verified token belongs to. The app calls this right after sign-in; a 404 here
    shows up as 'could not verify session'. There are no roles: everyone manages their own
    courses."""
    return {"id": user.id, "email": user.email}


# ==================== health ====================
health_router = APIRouter(tags=["health"])


@health_router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


routers = (auth_router, health_router, )
