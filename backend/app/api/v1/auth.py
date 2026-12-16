from fastapi import APIRouter, Depends

from app.core.security import CurrentUser, current_user

router = APIRouter(tags=["auth"])


@router.get("/auth/me")
def me(user: CurrentUser = Depends(current_user)) -> dict[str, str | None]:
    """Who the verified token belongs to. The app calls this right after sign-in; a 404 here
    shows up as 'could not verify session'. There are no roles: everyone manages their own
    courses."""
    return {"id": user.id, "email": user.email}
