from fastapi import APIRouter, Depends
from app.api.deps import get_repo
from app.core.config import get_settings
from app.core.security import CurrentUser, current_user
from app.repositories.learning_repo import LearningRepo

router = APIRouter(tags=["learning"])


@router.get("/courses/{course_id}/profile")
def profile(course_id: str, user: CurrentUser = Depends(current_user),
            repo: LearningRepo = Depends(get_repo)) -> dict:
    """Student Knowledge Profile. Answers are submitted only through /quiz/{session}/answer."""
    names = {c["id"]: c["name"] for c in repo.concepts(course_id)}
    mastery = repo.mastery(user.id, course_id)
    thr = get_settings().mastery_threshold
    return {"concepts": [{"concept_id": cid, "name": n,
                          "p_known": mastery.get(cid, (0.0, 0))[0],
                          "attempts": mastery.get(cid, (0.0, 0))[1],
                          "mastered": mastery.get(cid, (0.0, 0))[0] >= thr}
                         for cid, n in names.items()]}
