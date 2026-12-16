from fastapi import APIRouter, Depends

from app.api.deps import get_access, get_content_repo
from app.core.access import Access
from app.core.config import Settings, get_settings
from app.core.security import CurrentUser, current_user
from app.repositories.content_repo import ContentRepo
from app.schemas.stages import ReportIn, ReportOut

router = APIRouter(tags=["reports"])


@router.post("/questions/{question_id}/report", response_model=ReportOut)
def report(question_id: str, body: ReportIn, user: CurrentUser = Depends(current_user),
           repo: ContentRepo = Depends(get_content_repo),
           access: Access = Depends(get_access),
           s: Settings = Depends(get_settings)) -> ReportOut:
    access.question(user.id, question_id)
    _, quarantined = repo.add_report(question_id, user.id, body.reason, body.note,
                                     s.report_quarantine_threshold)
    return ReportOut(reported=True, quarantined=quarantined)


