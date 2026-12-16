from fastapi import APIRouter, Depends

from app.api.deps import get_access, get_repo
from app.core.access import Access
from app.core.config import get_settings
from app.core.security import CurrentUser, current_user
from app.repositories.learning_repo import LearningRepo
from app.schemas.stages import (
    AttemptHistoryOut,
    ConceptProgressOut,
    CourseProfileOut,
)

router = APIRouter(tags=["learning"])
WEAK_THRESHOLD = 0.50


@router.get("/courses/{course_id}/profile", response_model=CourseProfileOut)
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

