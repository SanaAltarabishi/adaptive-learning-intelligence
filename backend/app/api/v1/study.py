"""study (merged module).

"""
import asyncio
import json
import logging
from app.ai.agent import (AgentContext, StageTutor)
from app.ai.rag.answering import (RAGTutor)
from app.api.deps import (get_access, get_change_bus, get_content_repo, get_jobs_repo, get_learning, get_lesson_service, get_repo, get_stage_tutor, get_tutor)
from app.core.access import (Access)
from app.core.config import (get_settings)
from app.core.errors import (AppError)
from app.core.events import (ChangeBus)
from app.core.security import (CurrentUser, current_user)
from app.learning.lesson_service import (LessonService)
from app.learning.service import (LearningService)
from app.repositories.content_repo import (ContentRepo)
from app.repositories.jobs_repo import (JobsRepo, PRIORITY_PREFETCH, PRIORITY_QUESTIONS)
from app.repositories.learning_repo import (LearningRepo)
from app.schemas import (AskRequest, AskResponse, SourceOut)
from app.schemas import (AnswerIn, AnswerOut, AttemptHistoryOut, ConceptProgressOut, CourseProfileOut, QuestionOut, QuizNextOut, QuizStartOut, RecommendedOut, StageChatIn, StageChatOut, StageDetailOut, StageLessonOut, StageMapOut, StageOut)
from fastapi import (APIRouter, Depends, HTTPException)
from fastapi.responses import (StreamingResponse)
from typing import (Any, AsyncIterator)


# ==================== stages ====================
stages_router = APIRouter(tags=["stages"])


@stages_router.get("/courses/{course_id}/stages", response_model=StageMapOut)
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


@stages_router.post("/stages/{concept_id}/retry")
def retry_generation(concept_id: str, user: CurrentUser = Depends(current_user),
                     access: Access = Depends(get_access),
                     content: ContentRepo = Depends(get_content_repo),
                     jobs: JobsRepo = Depends(get_jobs_repo)) -> dict:
    access.concept(user.id, concept_id)
    content.set_concept_status(concept_id, "queued", None)
    jobs.enqueue_concept(concept_id, priority=PRIORITY_QUESTIONS)
    return {"queued": True}


@stages_router.get("/stages/{concept_id}", response_model=StageDetailOut)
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


@stages_router.get("/stages/{concept_id}/lesson", response_model=StageLessonOut)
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


@stages_router.get("/courses/{course_id}/stages/events")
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


# ==================== stage_chat ====================
log = logging.getLogger(__name__)
stage_chat_router = APIRouter(tags=["stage-chat"])

STREAM_ERROR = "The tutor could not finish this answer. Please try again."


async def _prepare(concept_id: str, body: StageChatIn, user: CurrentUser,
                   svc: LearningService, repo: LearningRepo):
    """Ownership + unlock check and quiz-context lookup, shared by both chat endpoints.
    Raises (404/403) BEFORE any streaming starts, so errors keep their normal HTTP status."""
    def _load():
        info = svc.assert_unlocked(user.id, concept_id, allow_preparing=True)
        active_q = (
            repo.get_question_for_chat(body.active_question_id, concept_id)
            if body.active_question_id
            else None
        )
        answered_item = None
        if body.last_question_id:
            answered_item = repo.get_question_for_chat(body.last_question_id, concept_id)
            if answered_item is not None:
                answered_item["selected_index"] = body.last_selected_index
        return info, active_q, answered_item

    info, active_q, answered_item = await asyncio.to_thread(_load)
    ctx = AgentContext(user_id=user.id, course_id=info.course_id, concept_id=concept_id)
    return ctx, info, [t.model_dump() for t in body.history], active_q, answered_item


@stage_chat_router.post("/stages/{concept_id}/chat", response_model=StageChatOut)
async def chat(concept_id: str, body: StageChatIn, user: CurrentUser = Depends(current_user),
               svc: LearningService = Depends(get_learning),
               repo: LearningRepo = Depends(get_repo),
               tutor: StageTutor = Depends(get_stage_tutor)) -> StageChatOut:
    ctx, info, history, active_q, answered_item = await _prepare(
        concept_id, body, user, svc, repo)
    res = await tutor.ask(ctx, info.name, info.description, body.message, history,
                          active_question=active_q, answered_item=answered_item)
    return StageChatOut(answer=res.answer, mode=res.mode,
                        sources=[SourceOut(**s.__dict__) for s in res.sources])


def _line(event: dict[str, Any]) -> str:
    return json.dumps(event, ensure_ascii=False) + "\n"


@stage_chat_router.post("/stages/{concept_id}/chat/stream")
async def chat_stream(concept_id: str, body: StageChatIn,
                      user: CurrentUser = Depends(current_user),
                      svc: LearningService = Depends(get_learning),
                      repo: LearningRepo = Depends(get_repo),
                      tutor: StageTutor = Depends(get_stage_tutor)) -> StreamingResponse:
    """Same contract as /chat, delivered as newline-delimited JSON events:
    {"type":"delta","text"} ... then {"type":"done","answer","sources","mode"} (authoritative,
    citation-sanitised; replaces the streamed text) or {"type":"error","message"}.
    If the client disconnects, the generator is cancelled and the Ollama request is closed."""
    ctx, info, history, active_q, answered_item = await _prepare(
        concept_id, body, user, svc, repo)

    async def events() -> AsyncIterator[str]:
        try:
            async for ev in tutor.ask_events(
                ctx, info.name, info.description, body.message, history,
                active_question=active_q, answered_item=answered_item,
            ):
                if ev["type"] == "done":
                    ev = {**ev, "sources": [SourceOut(**s.__dict__).model_dump()
                                            for s in ev["sources"]]}
                yield _line(ev)
        except asyncio.CancelledError:
            raise
        except AppError as exc:
            yield _line({"type": "error", "message": exc.message})
        except Exception:  # noqa: BLE001 - never leak internals to the client
            log.exception("chat stream failed")
            yield _line({"type": "error", "message": STREAM_ERROR})

    return StreamingResponse(
        events(), media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ==================== tutor ====================
tutor_router = APIRouter(prefix="/tutor", tags=["tutor"])


@tutor_router.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest, user: CurrentUser = Depends(current_user),
              access: Access = Depends(get_access),
              tutor: RAGTutor = Depends(get_tutor)) -> AskResponse:
    access.course(user.id, req.course_id)
    res = await tutor.ask(req.course_id, req.question)
    return AskResponse(answer=res.answer, sources=[SourceOut(**s.__dict__) for s in res.sources])


# ==================== quiz ====================
quiz_router = APIRouter(tags=["quiz"])


@quiz_router.post("/stages/{concept_id}/quiz/start", response_model=QuizStartOut)
def start(concept_id: str, user: CurrentUser = Depends(current_user),
          svc: LearningService = Depends(get_learning)) -> QuizStartOut:
    return QuizStartOut(session_id=svc.start_quiz(user.id, concept_id)["id"])


@quiz_router.get("/quiz/{session_id}/next", response_model=QuizNextOut)
def next_question(session_id: str, user: CurrentUser = Depends(current_user),
                  svc: LearningService = Depends(get_learning),
                  jobs: JobsRepo = Depends(get_jobs_repo)) -> QuizNextOut:
    step = svc.next_question(user.id, session_id)
    q = step.question
    if q is not None and step.wanted_difficulty is not None:
        # nothing close to the wanted difficulty: ask for more, in the background
        jobs.enqueue_concept(q.concept_id, priority=PRIORITY_PREFETCH,
                             difficulty=step.wanted_difficulty, topup=True)
    return QuizNextOut(outcome=step.outcome, question=QuestionOut(
        id=q.id, stem=q.stem, options=q.options, difficulty=q.difficulty) if q else None)


@quiz_router.post("/quiz/{session_id}/answer", response_model=AnswerOut)
def answer(session_id: str, body: AnswerIn, user: CurrentUser = Depends(current_user),
           svc: LearningService = Depends(get_learning)) -> AnswerOut:
    return AnswerOut(**svc.answer(user.id, session_id, body.question_id,
                                  body.selected_index).__dict__)


# ==================== learning ====================
learning_router = APIRouter(tags=["learning"])
WEAK_THRESHOLD = 0.50


@learning_router.get("/courses/{course_id}/profile", response_model=CourseProfileOut)
def profile(course_id: str, user: CurrentUser = Depends(current_user),
            repo: LearningRepo = Depends(get_repo),
            access: Access = Depends(get_access)) -> CourseProfileOut:
    """Student Knowledge Profile + Notebook-inspired stats, streak, weak areas and history."""
    access.course(user.id, course_id)
    bundle = repo.stage_map_bundle(user.id, course_id)  # concepts + mastery in one query
    concepts, mastery, mastered = bundle["concepts"], bundle["mastery"], bundle["mastered"]
    history = repo.attempt_history(user.id, course_id, limit=50)
    p_init = get_settings().bkt_p_init

    total_attempts = len(history)
    correct_attempts = sum(1 for h in history if h["correct"])
    accuracy = (correct_attempts / total_attempts) if total_attempts else 0.0
    streak = 0
    for h in history:
        if not h["correct"]:
            break
        streak += 1

    concept_items = [
        ConceptProgressOut(
            concept_id=c["id"],
            name=c["name"],
            p_known=mastery.get(c["id"], (p_init, 0))[0],
            attempts=mastery.get(c["id"], (p_init, 0))[1],
            mastered=c["id"] in mastered,
        )
        for c in concepts
    ]
    weak_concepts = [
        item.name
        for item in concept_items
        if item.attempts > 0 and item.p_known < WEAK_THRESHOLD and not item.mastered
    ]

    return CourseProfileOut(
        total_attempts=total_attempts,
        correct_attempts=correct_attempts,
        accuracy=round(accuracy, 4),
        current_streak=streak,
        mastered_count=len(mastered),
        weak_concepts=weak_concepts,
        concepts=concept_items,
        history=[AttemptHistoryOut(**h) for h in history],
    )


routers = (stages_router, stage_chat_router, tutor_router, quiz_router, learning_router, )
