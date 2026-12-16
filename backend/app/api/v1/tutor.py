from fastapi import APIRouter, Depends

from app.ai.rag.tutor import RAGTutor
from app.api.deps import get_access, get_tutor
from app.core.access import Access
from app.core.security import CurrentUser, current_user
from app.schemas.api import AskRequest, AskResponse, SourceOut

router = APIRouter(prefix="/tutor", tags=["tutor"])


@router.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest, user: CurrentUser = Depends(current_user),
              access: Access = Depends(get_access),
              tutor: RAGTutor = Depends(get_tutor)) -> AskResponse:
    access.course(user.id, req.course_id)
    res = await tutor.ask(req.course_id, req.question)
    return AskResponse(answer=res.answer, sources=[SourceOut(**s.__dict__) for s in res.sources])


