"""assessment (merged module).

"""
from app.api.deps import (get_access, get_learning_plan_repo, get_placement, get_repo, get_study_plan_generator)
from app.core.access import (Access)
from app.core.config import (get_settings)
from app.core.errors import (ValidationFailed)
from app.core.security import (CurrentUser, current_user)
from app.learning.placement_service import (PlacementService)
from app.learning.study_plan import (StudyPlanGenerator)
from app.repositories.plan_quiz_repo import (LearningPlanRepo)
from app.repositories.learning_repo import (LearningRepo)
from app.schemas import (PlacementResultOut, PlacementStatusOut, PlacementSubmitIn, PlacementTestOut)
from app.schemas import (LearningPlan, PlanAcceptOut, PlanGenerateIn, PlanOut)
from fastapi import (APIRouter, Depends)
from typing import (Annotated)


# ==================== placement ====================
placement_router = APIRouter(tags=["placement"])


@placement_router.get("/courses/{course_id}/placement", response_model=PlacementStatusOut)
def status(course_id: str, user: CurrentUser = Depends(current_user),
           svc: PlacementService = Depends(get_placement)) -> PlacementStatusOut:
    return PlacementStatusOut(**svc.status(user.id, course_id))


@placement_router.post("/courses/{course_id}/placement/start", response_model=PlacementStatusOut)
def start(course_id: str, user: CurrentUser = Depends(current_user),
          svc: PlacementService = Depends(get_placement)) -> PlacementStatusOut:
    return PlacementStatusOut(**svc.start(user.id, course_id))


@placement_router.post("/courses/{course_id}/placement/skip", response_model=PlacementStatusOut)
def skip(course_id: str, user: CurrentUser = Depends(current_user),
         svc: PlacementService = Depends(get_placement)) -> PlacementStatusOut:
    svc.skip(user.id, course_id)
    return PlacementStatusOut(**svc.status(user.id, course_id))


@placement_router.get("/placement/{session_id}/test", response_model=PlacementTestOut)
def test(session_id: str, user: CurrentUser = Depends(current_user),
         svc: PlacementService = Depends(get_placement)) -> PlacementTestOut:
    return PlacementTestOut(**svc.test(user.id, session_id))


@placement_router.post("/placement/{session_id}/submit", response_model=PlacementResultOut)
def submit(session_id: str, body: PlacementSubmitIn, user: CurrentUser = Depends(current_user),
           svc: PlacementService = Depends(get_placement)) -> PlacementResultOut:
    return PlacementResultOut(**svc.submit(
        user.id, session_id, [a.model_dump() for a in body.answers]))


# ==================== plans ====================
plans_router = APIRouter(tags=["learning-plans"])


@plans_router.get("/courses/{course_id}/plan", response_model=PlanOut | None)
def current_plan(
    course_id: str,
    user: Annotated[CurrentUser, Depends(current_user)],
    access: Annotated[Access, Depends(get_access)],
    plans: Annotated[LearningPlanRepo, Depends(get_learning_plan_repo)],
) -> PlanOut | None:
    access.course(user.id, course_id)
    row = plans.current(user.id, course_id)
    if not row:
        return None
    return PlanOut(
        id=row["id"],
        status=row["status"],
        reason=row.get("reason"),
        goal=row.get("goal"),
        daily_minutes=row.get("daily_minutes"),
        plan=LearningPlan.model_validate(row["plan"]),
    )


@plans_router.post("/courses/{course_id}/plan", response_model=PlanOut)
async def generate_plan(
    course_id: str,
    body: PlanGenerateIn,
    user: Annotated[CurrentUser, Depends(current_user)],
    access: Annotated[Access, Depends(get_access)],
    repo: Annotated[LearningRepo, Depends(get_repo)],
    plans: Annotated[LearningPlanRepo, Depends(get_learning_plan_repo)],
    generator: Annotated[StudyPlanGenerator, Depends(get_study_plan_generator)],
) -> PlanOut:
    access.course(user.id, course_id)
    course = repo.course_info(user.id, course_id)
    reason = body.reason.strip() if body.reason else None
    goal = body.goal.strip() if body.goal else None
    if plans.has_active(user.id, course_id) and not reason:
        raise ValidationFailed("Explain why you want the active plan changed")

    mastery = repo.mastery(user.id, course_id)
    mastered = repo.mastered_ids(user.id, course_id)
    settings = get_settings()
    concepts = [
        {
            "id": concept["id"],
            "name": concept["name"],
            "description": concept["description"],
            "p_known": mastery.get(concept["id"], (settings.bkt_p_init, 0))[0],
            "attempts": mastery.get(concept["id"], (settings.bkt_p_init, 0))[1],
            "mastered": concept["id"] in mastered,
        }
        for concept in repo.concepts(course_id)
    ]
    content = await generator.generate(
        course["title"],
        course["language"],
        concepts,
        reason,
        goal=goal,
        daily_minutes=body.daily_minutes,
    )
    saved = plans.create_draft(
        user.id,
        course_id,
        reason,
        content,
        goal=goal,
        daily_minutes=body.daily_minutes,
        max_per_day=settings.study_plan_max_revisions_per_day,
    )
    return PlanOut(
        id=saved["id"],
        status=saved["status"],
        reason=saved.get("reason"),
        goal=saved.get("goal"),
        daily_minutes=saved.get("daily_minutes"),
        plan=LearningPlan.model_validate(saved["plan"]),
    )


@plans_router.post("/plans/{plan_id}/accept", response_model=PlanAcceptOut)
def accept_plan(
    plan_id: str,
    user: Annotated[CurrentUser, Depends(current_user)],
    plans: Annotated[LearningPlanRepo, Depends(get_learning_plan_repo)],
) -> PlanAcceptOut:
    row = plans.accept(user.id, plan_id)
    return PlanAcceptOut(
        acknowledgment="Study plan accepted! Follow the stages at your own pace.",
        plan=PlanOut(
            id=row["id"],
            status=row["status"],
            reason=row.get("reason"),
            goal=row.get("goal"),
            daily_minutes=row.get("daily_minutes"),
            plan=LearningPlan.model_validate(row["plan"]),
        ),
    )


routers = (placement_router, plans_router, )
