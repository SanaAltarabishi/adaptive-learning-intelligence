from fastapi import APIRouter, Depends

from app.api.deps import get_placement
from app.core.security import CurrentUser, current_user
from app.learning.placement_service import PlacementService
from app.schemas.placement import (
    PlacementResultOut,
    PlacementStatusOut,
    PlacementSubmitIn,
    PlacementTestOut,
)

router = APIRouter(tags=["placement"])


@router.get("/courses/{course_id}/placement", response_model=PlacementStatusOut)
def status(course_id: str, user: CurrentUser = Depends(current_user),
           svc: PlacementService = Depends(get_placement)) -> PlacementStatusOut:
    return PlacementStatusOut(**svc.status(user.id, course_id))


@router.post("/courses/{course_id}/placement/start", response_model=PlacementStatusOut)
def start(course_id: str, user: CurrentUser = Depends(current_user),
          svc: PlacementService = Depends(get_placement)) -> PlacementStatusOut:
    return PlacementStatusOut(**svc.start(user.id, course_id))


@router.post("/courses/{course_id}/placement/skip", response_model=PlacementStatusOut)
def skip(course_id: str, user: CurrentUser = Depends(current_user),
         svc: PlacementService = Depends(get_placement)) -> PlacementStatusOut:
    svc.skip(user.id, course_id)
    return PlacementStatusOut(**svc.status(user.id, course_id))


@router.get("/placement/{session_id}/test", response_model=PlacementTestOut)
def test(session_id: str, user: CurrentUser = Depends(current_user),
         svc: PlacementService = Depends(get_placement)) -> PlacementTestOut:
    return PlacementTestOut(**svc.test(user.id, session_id))


@router.post("/placement/{session_id}/submit", response_model=PlacementResultOut)
def submit(session_id: str, body: PlacementSubmitIn, user: CurrentUser = Depends(current_user),
           svc: PlacementService = Depends(get_placement)) -> PlacementResultOut:
    return PlacementResultOut(**svc.submit(
        user.id, session_id, [a.model_dump() for a in body.answers]))
