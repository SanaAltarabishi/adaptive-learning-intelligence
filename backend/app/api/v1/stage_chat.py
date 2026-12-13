

from fastapi import APIRouter, Depends

from app.ai.agent.stage_tutor import StageTutor
from app.ai.agent.tools import AgentContext
from app.api.deps import get_learning, get_stage_tutor
from app.core.security import CurrentUser, current_user
from app.learning.service import LearningService
from app.schemas.stages import SourceOut, StageChatIn, StageChatOut

router = APIRouter(tags=["stage-chat"])


@router.post("/stages/{concept_id}/chat", response_model=StageChatOut)
async def chat(concept_id: str, body: StageChatIn, user: CurrentUser = Depends(current_user),
               svc: LearningService = Depends(get_learning),
               tutor: StageTutor = Depends(get_stage_tutor)) -> StageChatOut:
    info = svc.assert_unlocked(user.id, concept_id, allow_preparing=True)  # locked: no
    ctx = AgentContext(user_id=user.id, course_id=info.course_id, concept_id=concept_id)
    res = await tutor.ask(ctx, info.name, info.description, body.message,
                          [t.model_dump() for t in body.history])
    return StageChatOut(answer=res.answer, mode=res.mode,
                        sources=[SourceOut(**s.__dict__) for s in res.sources])


