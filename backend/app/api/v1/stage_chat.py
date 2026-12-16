import asyncio

from fastapi import APIRouter, Depends

from app.ai.agent.stage_tutor import AgentContext, StageTutor
from app.api.deps import get_learning, get_repo, get_stage_tutor
from app.core.security import CurrentUser, current_user
from app.learning.service import LearningService
from app.repositories.learning_repo import LearningRepo
from app.schemas.stages import SourceOut, StageChatIn, StageChatOut

router = APIRouter(tags=["stage-chat"])


@router.post("/stages/{concept_id}/chat", response_model=StageChatOut)
async def chat(concept_id: str, body: StageChatIn, user: CurrentUser = Depends(current_user),
               svc: LearningService = Depends(get_learning),
               repo: LearningRepo = Depends(get_repo),
               tutor: StageTutor = Depends(get_stage_tutor)) -> StageChatOut:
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
    res = await tutor.ask(
        ctx,
        info.name,
        info.description,
        body.message,
        [t.model_dump() for t in body.history],
        active_question=active_q,
        answered_item=answered_item,
    )
    return StageChatOut(answer=res.answer, mode=res.mode,
                        sources=[SourceOut(**s.__dict__) for s in res.sources])