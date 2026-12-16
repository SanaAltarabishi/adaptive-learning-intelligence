from dataclasses import dataclass
from enum import Enum

from app.learning.decisions import pick_question, target_difficulty


class QuizOutcome(str, Enum):
    CONTINUE = "continue"
    PASSED = "passed"
    FAILED = "failed"


@dataclass(frozen=True)
class QuizPolicy:
    min_attempts: int = 3
    max_attempts: int = 10
    threshold: float = 0.95


def evaluate_session(p_known: float, attempts: int, remaining_questions: int,
                     policy: QuizPolicy) -> QuizOutcome:
    """Mastery is decided here by BKT thresholds only, never by an LLM."""
    if attempts >= policy.min_attempts and p_known >= policy.threshold:
        return QuizOutcome.PASSED
    if attempts >= policy.max_attempts or remaining_questions <= 0:
        return QuizOutcome.FAILED
    return QuizOutcome.CONTINUE


REVIEW_QUESTIONS = 3
REVIEW_PASS_CORRECT = 2


def evaluate_review(correct: int, attempts: int, remaining_questions: int) -> QuizOutcome:
    """A review (concept already mastered): 3 questions, 2 right is a pass. It never changes
    the lock state, it only feeds the spaced-repetition schedule."""
    if attempts >= REVIEW_QUESTIONS or remaining_questions <= 0:
        needed = min(REVIEW_PASS_CORRECT, attempts)
        return QuizOutcome.PASSED if attempts and correct >= needed and correct / attempts >= 2 / 3 \
            else QuizOutcome.FAILED
    return QuizOutcome.CONTINUE


def stars_for(correct: int, total: int) -> int:
    if total <= 0:
        return 0
    ratio = correct / total
    return 3 if ratio >= 0.9 else 2 if ratio >= 0.75 else 1


def next_question_id(candidates: list[tuple[str, float]], asked: set[str],
                     p_known: float) -> str | None:
    """Adaptive selection: unseen questions only, difficulty tracks current mastery."""
    pool = [c for c in candidates if c[0] not in asked]
    return pick_question(pool, target_difficulty(p_known))


