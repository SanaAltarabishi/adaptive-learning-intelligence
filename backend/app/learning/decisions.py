from dataclasses import dataclass
from enum import Enum

from app.learning.stages import Stage, StageStatus


class ActionType(str, Enum):
    REVIEW = "review"
    CONTINUE = "continue"
    START = "start"
    DONE = "done"


@dataclass(frozen=True)
class Action:
    type: ActionType
    concept_id: str | None = None


def target_difficulty(p_known: float) -> float:
    """Adaptive assessment: harder questions as mastery grows, clamped to [0.1, 0.9]."""
    return min(0.9, max(0.1, p_known))


def choose_next(stages: list[Stage], due_review_concepts: list[str]) -> Action:
    """Deterministic policy: due review > unfinished stage > first available stage > done."""
    mastered = {s.concept_id for s in stages if s.status == StageStatus.MASTERED}
    for cid in due_review_concepts:
        if cid in mastered:
            return Action(ActionType.REVIEW, cid)
    for s in stages:
        if s.status == StageStatus.IN_PROGRESS:
            return Action(ActionType.CONTINUE, s.concept_id)
    for s in stages:
        if s.status == StageStatus.AVAILABLE:
            return Action(ActionType.START, s.concept_id)
    return Action(ActionType.DONE)


def pick_question(candidates: list[tuple[str, float]], target: float) -> str | None:
    """candidates: (question_id, difficulty). Closest difficulty; stable tie-break."""
    if not candidates:
        return None
    return min(candidates, key=lambda c: (abs(c[1] - target), c[0]))[0]


