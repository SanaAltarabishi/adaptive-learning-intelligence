from fastapi import APIRouter, Depends

from app.core.security import CurrentUser, current_user

router = APIRouter(tags=["auth"])


@router.get("/auth/me")
def me(user: CurrentUser = Depends(current_user)) -> dict[str, str]:
    """Who the verified token belongs to. The app calls this right after sign-in to learn the
    role (admin dashboard vs student home); a 404 here shows up as 'could not verify session'."""
    return {"id": user.id, "role": user.role}
