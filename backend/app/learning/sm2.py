from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class ReviewState:
    easiness: float = 2.5
    interval_days: int = 0
    repetitions: int = 0


def quality_from_outcome(correct: bool, difficulty: float) -> int:
    """Map a deterministic MCQ outcome to SM-2 quality 0-5 (no self-rating available)."""
    if not correct:
        return 2 if difficulty < 0.5 else 1
    return 5 if difficulty < 0.34 else 4 if difficulty < 0.67 else 3


def quality_from_session(correct: int, total: int, passed: bool) -> int:
    """One SM-2 review per quiz SESSION (not per answer). Quality from session accuracy."""
    if total <= 0:
        return 0
    ratio = correct / total
    if not passed:
        return 2 if ratio >= 0.5 else 1
    return 5 if ratio >= 0.9 else 4 if ratio >= 0.75 else 3


def review(state: ReviewState, quality: int) -> ReviewState:
    """Original SM-2 (Wozniak, 1990)."""
    if not 0 <= quality <= 5:
        raise ValueError("quality must be in 0..5")
    if quality < 3:
        reps, interval = 0, 1
    else:
        reps = state.repetitions + 1
        if reps == 1:
            interval = 1
        elif reps == 2:
            interval = 6
        else:
            interval = round(state.interval_days * state.easiness)
    ef = state.easiness + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02))
    return ReviewState(easiness=max(1.3, ef), interval_days=interval, repetitions=reps)


def next_due(now: datetime, state: ReviewState) -> datetime:
    return now.astimezone(timezone.utc) + timedelta(days=state.interval_days)


