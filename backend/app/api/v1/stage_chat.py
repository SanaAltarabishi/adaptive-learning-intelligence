import asyncio
import json
import logging
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse

from app.ai.agent.stage_tutor import AgentContext, StageTutor
from app.api.deps import get_learning, get_repo, get_stage_tutor
from app.core.errors import AppError
from app.core.security import CurrentUser, current_user
from app.learning.service import LearningService
from app.repositories.learning_repo import LearningRepo
from app.schemas.stages import SourceOut, StageChatIn, StageChatOut

log = logging.getLogger(__name__)
router = APIRouter(tags=["stage-chat"])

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


@router.post("/stages/{concept_id}/chat", response_model=StageChatOut)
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


@router.post("/stages/{concept_id}/chat/stream")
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
