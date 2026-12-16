from fastapi import APIRouter, Depends

from app.api.deps import get_placement
from app.core.security import CurrentUser, current_user
from app.learning.placement_service import PlacementService
from app.schemas.placement import (
    PlacementAnswerIn,
    PlacementAnswerOut,
    PlacementNextOut,
    PlacementStatusOut,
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


@router.get("/placement/{session_id}/next", response_model=PlacementNextOut)
def next_question(session_id: str, user: CurrentUser = Depends(current_user),
                  svc: PlacementService = Depends(get_placement)) -> PlacementNextOut:
    return PlacementNextOut(**svc.next(user.id, session_id))


@router.post("/placement/{session_id}/answer", response_model=PlacementAnswerOut)
def answer(session_id: str, body: PlacementAnswerIn, user: CurrentUser = Depends(current_user),
           svc: PlacementService = Depends(get_placement)) -> PlacementAnswerOut:
    return PlacementAnswerOut(**svc.answer(user.id, session_id, body.question_id,
                                           body.selected_index))
