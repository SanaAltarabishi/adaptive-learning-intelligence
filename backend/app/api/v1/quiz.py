from fastapi import APIRouter, Depends

from app.api.deps import get_jobs_repo, get_learning
from app.core.security import CurrentUser, current_user
from app.learning.service import LearningService
from app.repositories.jobs_repo import PRIORITY_PREFETCH, JobsRepo
from app.schemas.stages import AnswerIn, AnswerOut, QuestionOut, QuizNextOut, QuizStartOut

router = APIRouter(tags=["quiz"])


@router.post("/stages/{concept_id}/quiz/start", response_model=QuizStartOut)
def start(concept_id: str, user: CurrentUser = Depends(current_user),
          svc: LearningService = Depends(get_learning)) -> QuizStartOut:
    return QuizStartOut(session_id=svc.start_quiz(user.id, concept_id)["id"])


@router.get("/quiz/{session_id}/next", response_model=QuizNextOut)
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


@router.post("/quiz/{session_id}/answer", response_model=AnswerOut)
def answer(session_id: str, body: AnswerIn, user: CurrentUser = Depends(current_user),
           svc: LearningService = Depends(get_learning)) -> AnswerOut:
    return AnswerOut(**svc.answer(user.id, session_id, body.question_id,
                                  body.selected_index).__dict__)


