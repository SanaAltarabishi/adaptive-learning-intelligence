from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from app.learning.graph import CycleDetected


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




