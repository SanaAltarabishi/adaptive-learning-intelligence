"""Adaptive placement test: pure logic (no DB, no LLM).

Walk the prerequisite graph in topological order and binary-search the student's frontier:
a correct answer on concept X means X and everything before it is probably known; a wrong
answer means X and everything after it is probably unknown. 5 probes are enough for ~30
concepts, and only the probed concepts need questions (fits lazy generation).

One MCQ is weak evidence (25% guess rate), so the frontier concept is asked a second time
with a different question. Concepts are only PLACED OUT (treated as mastered, with an early
review scheduled) when that confirmation passes; otherwise the result is only a softer
prior for p_known."""

import copy
from dataclasses import dataclass, field

MAX_PROBES = 5  # search questions; +1 confirmation question at the end
P_PLACED_OUT = 0.90  # shown on the stage; the stage is also flagged mastered
P_KNOWN_SOFT = 0.45  # probably known but not enough evidence to skip
P_UNKNOWN_BASE = 0.15  # after the frontier; + up to 0.15 depending on the level
PROBE_DIFFICULTY = 0.5


@dataclass
class PlacementState:
    order: list[str]  # topological order of concept ids
    answers: dict[str, bool] = field(
        default_factory=dict
    )  # current belief per probed concept
    confirmed: list[str] = field(default_factory=list)  # answered correctly twice
    unconfirmable: list[str] = field(
        default_factory=list
    )  # no second question available
    used: list[str] = field(default_factory=list)  # question ids already asked
    asked: int = 0  # questions answered so far
    current: dict | None = None  # {"concept_id", "question_id"} being asked

    @property
    def lo(self) -> int:
        """First index not yet known to be 'known'."""
        idx = [self.order.index(c) + 1 for c, ok in self.answers.items() if ok]
        return max(idx, default=0)

    @property
    def hi(self) -> int:
        """First index known to be 'unknown' (exclusive end of the search window)."""
        idx = [self.order.index(c) for c, ok in self.answers.items() if not ok]
        return min(idx, default=len(self.order))

    def to_dict(self) -> dict:
        return {
            "order": self.order,
            "answers": self.answers,
            "confirmed": self.confirmed,
            "unconfirmable": self.unconfirmable,
            "used": self.used,
            "asked": self.asked,
            "current": self.current,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "PlacementState":
        return cls(
            order=list(d["order"]),
            answers=dict(d.get("answers") or {}),
            confirmed=list(d.get("confirmed") or []),
            unconfirmable=list(d.get("unconfirmable") or []),
            used=list(d.get("used") or []),
            asked=int(d.get("asked") or 0),
            current=d.get("current"),
        )


@dataclass(frozen=True)
class PlacementResult:
    level: float  # 0..1, share of the roadmap below the frontier
    placed_out: tuple[str, ...]  # concepts treated as mastered (provisionally)
    priors: dict[str, float]  # p_known per concept
    correct_probes: int


def max_questions(state: PlacementState) -> int:
    """Upper bound shown to the student: the search probes plus one confirmation."""
    return min(MAX_PROBES, len(state.order)) + (1 if state.order else 0)


def next_probe(state: PlacementState) -> str | None:
    """Concept to ask about next. Either the middle of the remaining window (search), or,
    once the frontier is found, a SECOND question on the last concept answered correctly
    (confirmation: one MCQ can be a lucky guess, two in a row rarely are).
    None when the test is over."""
    if state.asked >= max_questions(state):
        return None
    if state.lo < state.hi and state.asked < MAX_PROBES:
        return state.order[(state.lo + state.hi) // 2]
    if state.lo > 0:
        c = state.order[state.lo - 1]
        if (
            state.answers.get(c)
            and c not in state.confirmed
            and c not in state.unconfirmable
        ):
            return c
    return None


def record(state: PlacementState, concept_id: str, correct: bool) -> None:
    state.asked += 1
    if concept_id in state.answers and state.answers[concept_id]:  # a confirmation
        if correct:
            state.confirmed.append(concept_id)
        else:
            state.answers[concept_id] = False  # it was a guess: search resumes below
        return
    state.answers[concept_id] = correct


def skip_confirmation(state: PlacementState, concept_id: str) -> None:
    """No second question exists for this concept: fall back to the 2-correct-probes rule."""
    state.unconfirmable.append(concept_id)


def lookahead(state: PlacementState, depth: int = 2) -> list[str]:
    """Concepts that may be probed in the next `depth` steps, whichever way the student answers."""
    cid = next_probe(state)
    if cid is None:
        return []
    out: list[str] = []
    frontier = [state]
    for _ in range(max(1, depth)):
        next_frontier: list[PlacementState] = []
        for st in frontier:
            cur = next_probe(st)
            if cur is None:
                continue
            for outcome in (True, False):
                sim = copy.deepcopy(st)
                record(sim, cur, outcome)
                nxt = next_probe(sim)
                if nxt is not None:
                    if nxt not in out:
                        out.append(nxt)
                    next_frontier.append(sim)
        frontier = next_frontier
    return out


def decide(state: PlacementState, min_correct: int = 2) -> PlacementResult:
    n = len(state.order)
    correct = sum(1 for ok in state.answers.values() if ok)
    lo = min(state.lo, max(0, n - 1))  # never place out the whole course
    level = lo / n if n else 0.0
    frontier_ok = lo > 0 and state.order[lo - 1] in state.confirmed
    place = lo if (frontier_ok or (correct >= min_correct and lo > 0)) else 0
    priors: dict[str, float] = {}
    for i, cid in enumerate(state.order):
        if i < place:
            priors[cid] = P_PLACED_OUT
        elif i < lo:
            priors[cid] = P_KNOWN_SOFT
        else:
            priors[cid] = round(P_UNKNOWN_BASE + 0.15 * level, 3)
    return PlacementResult(level, tuple(state.order[:place]), priors, correct)
