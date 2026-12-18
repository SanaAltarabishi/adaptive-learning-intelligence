"""rules (merged module).
- difficulty: Question difficulty: calibration from real results and the in-session staircase.
"""
from dataclasses import (dataclass)
from datetime import (datetime, timedelta, timezone)
from enum import (Enum)
from graphlib import (CycleError, TopologicalSorter)
from typing import (Iterable, Mapping)


# ==================== bkt ====================
@dataclass(frozen=True)
class BKTParams:
    p_init: float = 0.2
    p_learn: float = 0.15
    p_slip: float = 0.1
    p_guess: float = 0.2

    def __post_init__(self) -> None:
        for name in ("p_init", "p_learn", "p_slip", "p_guess"):
            v = getattr(self, name)
            if not 0.0 <= v <= 1.0:
                raise ValueError(f"{name} must be in [0, 1], got {v}")
        if self.p_slip + self.p_guess >= 1.0:
            raise ValueError("p_slip + p_guess must be < 1 (model degeneracy)")


def update_mastery(p_known: float, correct: bool, params: BKTParams) -> float:
    """Standard BKT: Bayesian posterior given the observation, then learning transition."""
    if correct:
        num = p_known * (1 - params.p_slip)
        den = num + (1 - p_known) * params.p_guess
    else:
        num = p_known * params.p_slip
        den = num + (1 - p_known) * (1 - params.p_guess)
    posterior = num / den if den > 0 else p_known
    return posterior + (1 - posterior) * params.p_learn


def update_mastery_weighted(p_known: float, correct: bool, params: BKTParams,
                            weight: float = 1.0) -> float:
    """Same as update_mastery but moves only `weight` of the way (0..1).
    Used for questions the student has already seen: memorising must not count as learning."""
    new = update_mastery(p_known, correct, params)
    w = min(1.0, max(0.0, weight))
    return p_known + (new - p_known) * w


def is_mastered(p_known: float, threshold: float = 0.95) -> bool:
    return p_known >= threshold


# ==================== sm2 ====================
@dataclass(frozen=True)
class ReviewState:
    easiness: float = 2.5
    interval_days: int = 0
    repetitions: int = 0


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


# ==================== difficulty ====================
MIN_CALIBRATION_ATTEMPTS = 20
STEP = 0.2
LOW, HIGH = 0.1, 0.9
GAP_FOR_TOPUP = 0.2              # a gap this big between wanted and available -> generate more


def effective_difficulty(tier: float, attempts: int, correct: int,
                         min_attempts: int = MIN_CALIBRATION_ATTEMPTS) -> float:
    """The requested tier until enough students answered; then the measured one
    (share of wrong answers), blended so one odd cohort cannot flip a question."""
    if attempts < min_attempts:
        return tier
    measured = 1.0 - correct / attempts
    weight = min(1.0, attempts / (attempts + min_attempts))   # 0.5 at 20 attempts, rises
    return round(min(0.95, max(0.05, (1 - weight) * tier + weight * measured)), 3)


def staircase_target(start_p: float, outcomes: list[bool]) -> float:
    """Start at the student's level (start_p). Two correct answers in a row make the next
    question harder, one wrong answer makes it easier."""
    level = min(HIGH, max(LOW, start_p))
    streak = 0
    for ok in outcomes:
        if ok:
            streak += 1
            if streak >= 2:
                level, streak = min(HIGH, level + STEP), 0
        else:
            level, streak = max(LOW, level - STEP), 0
    return round(level, 3)


# ==================== stages ====================
class StageStatus(str, Enum):
    LOCKED = "locked"
    AVAILABLE = "available"
    IN_PROGRESS = "in_progress"
    MASTERED = "mastered"
    PREPARING = "preparing"  # unlocked, but its questions are still being generated


@dataclass(frozen=True)
class Stage:
    concept_id: str
    order: int
    status: StageStatus
    p_known: float
    attempts: int


def stable_order(concept_order: list[str], prereqs: Mapping[str, Iterable[str]]) -> list[str]:
    """Kahn's algorithm; among ready nodes always take the smallest original position,
    so the stage map is deterministic and follows the authored sequence."""
    pos = {c: i for i, c in enumerate(concept_order)}
    deps = {c: {d for d in prereqs.get(c, ()) if d in pos and d != c} for c in concept_order}
    remaining = dict(deps)
    out: list[str] = []
    while remaining:
        ready = [c for c, d in remaining.items() if not d]
        if not ready:
            raise CycleDetected(f"Prerequisite cycle among: {sorted(remaining)}")
        nxt = min(ready, key=lambda c: pos[c])
        out.append(nxt)
        del remaining[nxt]
        for d in remaining.values():
            d.discard(nxt)
    return out


def effective_prereqs(concept_order: list[str],
                      prereqs: Mapping[str, Iterable[str]]) -> dict[str, list[str]]:
    """Explicit prerequisites, plus a linear fallback: a concept with no declared prerequisite
    (other than the very first) depends on the one before it in topological order. Without
    this a weak LLM that returns no prerequisites makes every stage open at once and the
    roadmap has nothing locked. Edges only point backwards in topological order -> no cycle."""
    order = stable_order(concept_order, prereqs)
    known = set(order)
    out = {c: [d for d in prereqs.get(c, ()) if d in known and d != c] for c in order}
    for i, c in enumerate(order):
        if i > 0 and not out[c]:
            out[c] = [order[i - 1]]
    return out


def compute_stages(
    concept_order: list[str],
    prereqs: Mapping[str, Iterable[str]],
    mastery: Mapping[str, float],
    attempts: Mapping[str, int],
    question_counts: Mapping[str, int],
    threshold: float,
    min_questions: int,
    mastered: Iterable[str] | None = None,
) -> list[Stage]:
    """`mastered`: concept ids with a sticky mastery flag (set when a quiz is PASSED).
    A later review that lowers p_known must NOT re-lock the stages built on top of it.
    If omitted, falls back to p_known >= threshold (old behaviour)."""
    mastered_set = None if mastered is None else set(mastered)
    order = stable_order(concept_order, prereqs)
    prereqs = effective_prereqs(concept_order, prereqs)
    status: dict[str, StageStatus] = {}
    result: list[Stage] = []
    for i, cid in enumerate(order):
        p = mastery.get(cid, 0.0)
        # Order matters: mastered > locked > preparing > playable.
        # A stage is locked until EVERY prerequisite is mastered. A prerequisite whose
        # questions are not ready yet still blocks (the old code let it through, which
        # unlocked later stages by accident).
        is_mastered = (cid in mastered_set) if mastered_set is not None else p >= threshold
        if is_mastered:
            st = StageStatus.MASTERED
        elif any(status.get(d) != StageStatus.MASTERED
                 for d in prereqs.get(cid, ()) if d in status):
            st = StageStatus.LOCKED
        elif question_counts.get(cid, 0) < min_questions:
            st = StageStatus.PREPARING
        elif attempts.get(cid, 0) > 0:
            st = StageStatus.IN_PROGRESS
        else:
            st = StageStatus.AVAILABLE
        status[cid] = st
        result.append(Stage(cid, i, st, p, attempts.get(cid, 0)))
    return result


def is_playable(status: StageStatus) -> bool:
    return status in (StageStatus.AVAILABLE, StageStatus.IN_PROGRESS, StageStatus.MASTERED)


# ==================== decisions ====================
class ActionType(str, Enum):
    REVIEW = "review"
    CONTINUE = "continue"
    START = "start"
    DONE = "done"


@dataclass(frozen=True)
class Action:
    type: ActionType
    concept_id: str | None = None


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


# ==================== graph ====================
class CycleDetected(ValueError):
    pass


def topological_order(prereqs: Mapping[str, Iterable[str]]) -> list[str]:
    """prereqs maps concept -> its prerequisites. Returns prerequisites-first order."""
    graph = {k: set(v) for k, v in prereqs.items()}
    for deps in list(graph.values()):
        for d in deps:
            graph.setdefault(d, set())
    try:
        return list(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise CycleDetected(f"Prerequisite cycle: {exc.args[1]}") from exc


# ==================== quiz ====================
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
