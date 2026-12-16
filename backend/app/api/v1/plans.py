from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import (
    get_access,
    get_learning_plan_repo,
    get_repo,
    get_study_plan_generator,
)
from app.core.access import Access
from app.core.config import get_settings
from app.core.errors import ValidationFailed
from app.core.security import CurrentUser, current_user
from app.learning.study_plan import StudyPlanGenerator
from app.repositories.learning_plan_repo import LearningPlanRepo
from app.repositories.learning_repo import LearningRepo
from app.schemas.plans import (
    LearningPlan,
    PlanAcceptOut,
    PlanGenerateIn,
    PlanOut,
)

router = APIRouter(tags=["learning-plans"])


@router.get("/courses/{course_id}/plan", response_model=PlanOut | None)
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


@router.post("/courses/{course_id}/plan", response_model=PlanOut)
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


@router.post("/plans/{plan_id}/accept", response_model=PlanAcceptOut)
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
