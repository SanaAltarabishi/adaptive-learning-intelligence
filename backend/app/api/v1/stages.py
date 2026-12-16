from fastapi import APIRouter, Depends

from app.api.deps import (
    get_access,
    get_content_repo,
    get_jobs_repo,
    get_learning,
    get_lesson_service,
    get_repo,
)
from app.core.access import Access
from app.core.config import get_settings
from app.core.security import CurrentUser, current_user
from app.learning.lesson_service import LessonService
from app.learning.service import LearningService
from app.repositories.content_repo import ContentRepo
from app.repositories.jobs_repo import PRIORITY_PREFETCH, PRIORITY_QUESTIONS, JobsRepo
from app.repositories.learning_repo import LearningRepo
from app.schemas.stages import (
    RecommendedOut,
    SourceOut,
    StageDetailOut,
    StageLessonOut,
    StageMapOut,
    StageOut,
)

router = APIRouter(tags=["stages"])


@router.get("/courses/{course_id}/stages", response_model=StageMapOut)
def stage_map(course_id: str, user: CurrentUser = Depends(current_user),
              svc: LearningService = Depends(get_learning),
              content: ContentRepo = Depends(get_content_repo),
              jobs: JobsRepo = Depends(get_jobs_repo),
              access: Access = Depends(get_access)) -> StageMapOut:
    access.course(user.id, course_id)
    course_status, views, action, prereqs, active_placement = svc.stage_map_fast(user.id, course_id)

    urgent, ahead = svc.content_requests(course_id, views, prereqs)
    if active_placement:
        urgent, ahead = [], []

    prefetch_on = get_settings().stage_prefetch
    batch = [(cid, PRIORITY_QUESTIONS) for cid in urgent]
    if prefetch_on:
        batch.extend((cid, PRIORITY_PREFETCH) for cid in ahead)

    if batch:
        content.set_concepts_queued([cid for cid, _ in batch])
        jobs.enqueue_concepts_batch(batch)
        queued = {cid for cid, _ in batch}
        for v in views:
            if v.concept_id in queued:
                v.content_status = "queued"

    return StageMapOut(
        course_status=course_status,
        stages=[StageOut(**v.__dict__) for v in views],
        recommended=RecommendedOut(type=action.type.value, concept_id=action.concept_id),
        mastered_count=sum(v.status == "mastered" for v in views),
        total_count=len(views),
    )


@router.post("/stages/{concept_id}/retry")
def retry_generation(concept_id: str, user: CurrentUser = Depends(current_user),
                     access: Access = Depends(get_access),
                     content: ContentRepo = Depends(get_content_repo),
                     jobs: JobsRepo = Depends(get_jobs_repo)) -> dict:
    access.concept(user.id, concept_id)
    content.set_concept_status(concept_id, "queued", None)
    jobs.enqueue_concept(concept_id, priority=PRIORITY_QUESTIONS)
    return {"queued": True}


@router.get("/stages/{concept_id}", response_model=StageDetailOut)
def stage_detail(concept_id: str, user: CurrentUser = Depends(current_user),
                 svc: LearningService = Depends(get_learning),
                 repo: LearningRepo = Depends(get_repo),
                 access: Access = Depends(get_access)) -> StageDetailOut:
    access.concept(user.id, concept_id)
    info = repo.concept_info(concept_id)
    views, _ = svc.stage_map(user.id, info.course_id)
    v = next(v for v in views if v.concept_id == concept_id)
    return StageDetailOut(concept_id=v.concept_id, name=v.name, description=v.description,
                          status=v.status, p_known=v.p_known, content_status=v.content_status)


@router.get("/stages/{concept_id}/lesson", response_model=StageLessonOut)
def stage_lesson(
    concept_id: str,
    user: CurrentUser = Depends(current_user),
    lessons: LessonService = Depends(get_lesson_service),
) -> StageLessonOut:
    """DB-only read (ownership and lock are checked inside). Never waits for the LLM."""
    res = lessons.read_for_stage(user.id, concept_id)
    return StageLessonOut(
        concept_id=res.concept_id,
        title=res.title,
        mode=res.mode,
        status=res.status,
        content=res.content,
        sources=[SourceOut(**s) for s in res.sources],
    )


