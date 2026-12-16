import asyncio

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse

from app.api.deps import (
    get_access,
    get_change_bus,
    get_content_repo,
    get_jobs_repo,
    get_learning,
    get_lesson_service,
    get_repo,
)
from app.core.access import Access
from app.core.config import get_settings
from app.core.events import ChangeBus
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
    course_status, views, action, prereqs, placement_pending = svc.stage_map(user.id, course_id)

    urgent, ahead = svc.content_requests(course_id, views, prereqs)
    if placement_pending:
        # The level test comes first: no stage is generated before it (or its skip), so the
        # first stage can be built to fit the level.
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
    _, views, *_ = svc.stage_map(user.id, info.course_id)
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
        quality=res.quality,
        content=res.content,
        sources=[SourceOut(**s) for s in res.sources],
    )


@router.get("/courses/{course_id}/stages/events")
async def stage_events(
    course_id: str,
    user: CurrentUser = Depends(current_user),
    access: Access = Depends(get_access),
    bus: ChangeBus = Depends(get_change_bus),
) -> StreamingResponse:
    """Server-sent events: wakes the client when this course's content changes (worker
    finished a stage, lesson ready...). Driven by Postgres NOTIFY, so the server does NOT poll
    the database. Ownership is checked once on connect; the stream is closed after
    STAGE_EVENTS_MAX_SECONDS so the client reconnects with a fresh token."""
    await asyncio.to_thread(access.course, user.id, course_id)
    if not bus.connected:
        raise HTTPException(status_code=503, detail="Realtime updates unavailable",
                            headers={"Retry-After": "5"})
    s = get_settings()

    async def stream():
        loop = asyncio.get_running_loop()
        deadline = loop.time() + s.stage_events_max_seconds
        queue = bus.subscribe(course_id)
        try:
            yield "retry: 3000\nevent: ready\ndata: {}\n\n"
            while bus.connected:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    break
                try:
                    await asyncio.wait_for(
                        queue.get(), timeout=min(s.stage_events_keepalive_seconds, remaining))
                    yield "event: changed\ndata: {}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            bus.unsubscribe(course_id, queue)

    return StreamingResponse(
        stream(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
