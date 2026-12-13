

from fastapi import APIRouter, Depends

from app.api.deps import get_content_repo, get_jobs_repo, get_learning, get_repo
from app.core.errors import NotFoundError
from app.core.security import CurrentUser, current_user
from app.learning.service import LearningService
from app.core.config import get_settings
from app.repositories.content_repo import ContentRepo
from app.repositories.jobs_repo import JobsRepo
from app.repositories.learning_repo import LearningRepo
from app.schemas.stages import (CourseOut, RecommendedOut, StageDetailOut, StageMapOut,
                                StageOut)

router = APIRouter(tags=["stages"])


@router.get("/courses", response_model=list[CourseOut])
def courses(_: CurrentUser = Depends(current_user),
            repo: LearningRepo = Depends(get_repo)) -> list[CourseOut]:
    return [CourseOut(**c) for c in repo.list_courses()]


@router.get("/courses/{course_id}/stages", response_model=StageMapOut)
def stage_map(course_id: str, user: CurrentUser = Depends(current_user),
              svc: LearningService = Depends(get_learning),
              content: ContentRepo = Depends(get_content_repo),
              jobs: JobsRepo = Depends(get_jobs_repo)) -> StageMapOut:
    info = content.course_status(course_id)
    if not info:
        raise NotFoundError("Course not found")
    views, action = svc.stage_map(user.id, course_id)
    # Lazy generation: opening the map is what asks for the questions of the stages the
    # student can reach. Idempotent - polling this endpoint never creates duplicate jobs.
    urgent, ahead = svc.content_requests(course_id, views)
    for cid in urgent:
        content.set_concept_status(cid, "queued", None)
        jobs.enqueue_concept(cid, priority=10)
    if get_settings().stage_prefetch:
        for cid in ahead:
            content.set_concept_status(cid, "queued", None)
            jobs.enqueue_concept(cid, priority=0)
    queued = set(urgent) | (set(ahead) if get_settings().stage_prefetch else set())
    for v in views:
        if v.concept_id in queued:
            v.content_status = "queued"
    return StageMapOut(
        course_status=info["status"], stages=[StageOut(**v.__dict__) for v in views],
        recommended=RecommendedOut(type=action.type.value, concept_id=action.concept_id),
        mastered_count=sum(v.status == "mastered" for v in views), total_count=len(views))


@router.post("/stages/{concept_id}/retry")
def retry_generation(concept_id: str, _: CurrentUser = Depends(current_user),
                     content: ContentRepo = Depends(get_content_repo),
                     jobs: JobsRepo = Depends(get_jobs_repo)) -> dict:
    """The student pressed "try again" on a stage whose question generation failed."""
    if content.concept_course_and_name(concept_id) is None:
        raise NotFoundError("Stage not found")
    content.set_concept_status(concept_id, "queued", None)
    jobs.enqueue_concept(concept_id, priority=10)
    return {"queued": True}


@router.get("/stages/{concept_id}", response_model=StageDetailOut)
def stage_detail(concept_id: str, user: CurrentUser = Depends(current_user),
                 svc: LearningService = Depends(get_learning),
                 repo: LearningRepo = Depends(get_repo)) -> StageDetailOut:
    info = repo.concept_info(concept_id)
    views, _ = svc.stage_map(user.id, info.course_id)
    v = next(v for v in views if v.concept_id == concept_id)
    return StageDetailOut(concept_id=v.concept_id, name=v.name, description=v.description,
                          status=v.status, p_known=v.p_known, content_status=v.content_status)


