"""Fixed placement test: pure logic (no DB, no LLM, no clock).

How it works
1. After processing, `select_concepts` picks up to 10 representative concepts, evenly spread over
   the topological order (so every knowledge area and depth of the course is covered).
2. Their questions are generated and validated in the background; the course only becomes
   `ready` when every selected concept has valid questions (`decide_readiness`).
3. The test is frozen (`pick_questions`): the same questions, in the same order, for every student.
4. The student answers everything, then submits once. `grade` + `estimate` turn the answers into
   one result per concept (deterministic: same answers, same result).

The result only sets the STARTING point: the initial BKT probability (p_init) and the starting
question difficulty of each stage. It never marks a stage as mastered and never unlocks
anything: every stage is still earned by passing its own quiz."""

from dataclasses import dataclass
from typing import Iterable, Sequence

MIN_STAGES_FOR_PLACEMENT = 4  # fewer stages than this: no level test is offered
MAX_TEST_CONCEPTS = 10
QUESTIONS_PER_CONCEPT = 2
GUESS_RATE = 0.25  # four options: a blind guess is right a quarter of the time
P_INIT_CEILING = 0.5  # a level test alone never makes a stage "probably mastered"
START_EASIEST = 0.3  # first quiz difficulty for a concept the student does not know
START_SPAN = 0.4  # ... up to 0.7 for a concept the student knows well


def select_concepts(order: Sequence[str], max_concepts: int = MAX_TEST_CONCEPTS) -> list[str]:
    """Evenly spaced concepts over the topological order, first and last included.
    Courses with fewer than MIN_STAGES_FOR_PLACEMENT concepts get no test."""
    n = len(order)
    if n < MIN_STAGES_FOR_PLACEMENT:
        return []
    k = min(n, max(2, max_concepts))
    if k == n:
        return list(order)
    picks = sorted({round(i * (n - 1) / (k - 1)) for i in range(k)})
    return [order[i] for i in picks]


def question_problems(stem: str, options: Sequence[str], correct_index: int,
                      explanation: str | None = None) -> list[str]:
    """Why a stored question must NOT be used in the level test (empty list = valid)."""
    problems: list[str] = []
    if not isinstance(stem, str) or len(stem.strip()) < 10:
        problems.append("stem_too_short")
    opts = [o.strip() for o in options if isinstance(o, str)]
    if len(opts) != len(options) or len(opts) < 3 or any(not o for o in opts):
        problems.append("bad_options")
    elif len({o.lower() for o in opts}) != len(opts):
        problems.append("duplicate_options")
    if not isinstance(correct_index, int) or not 0 <= correct_index < len(options):
        problems.append("bad_correct_index")
    return problems


def pick_questions(questions: Iterable, per_concept: int = QUESTIONS_PER_CONCEPT) -> list:
    """Deterministic choice among a concept's valid questions: with two or more, the easiest
    and the hardest (a wider signal than two similar questions). Ties break on id."""
    ranked = sorted(questions, key=lambda q: (q.difficulty, q.id))
    if len(ranked) <= per_concept:
        return ranked
    if per_concept == 1:
        return [ranked[len(ranked) // 2]]
    middle = per_concept - 2
    chosen = [ranked[0], *ranked[1:1 + middle], ranked[-1]]
    return sorted(chosen, key=lambda q: (q.difficulty, q.id))


@dataclass(frozen=True)
class ConceptSupply:
    concept_id: str
    valid: int  # valid active questions stored for the concept
    generating: bool  # a generation job for it is still queued or running


def decide_readiness(supply: Sequence[ConceptSupply],
                     per_concept: int = QUESTIONS_PER_CONCEPT) -> str:
    """'none' (no test for this course) | 'failed' | 'waiting' | 'ready'."""
    if not supply:
        return "none"
    if any(s.valid == 0 and not s.generating for s in supply):
        return "failed"
    if any(s.generating and s.valid < per_concept for s in supply):
        return "waiting"
    return "ready"


@dataclass(frozen=True)
class ConceptResult:
    concept_id: str
    tested: bool
    correct: int
    total: int
    score: float  # 0..1, guessing-corrected; estimated from the nearest tested concept if untested
    p_init: float  # initial BKT P(known) for the stage


def grade(items: Sequence[tuple[str, str, int]],
          answers: dict[str, int]) -> dict[str, tuple[int, int]]:
    """items = (concept_id, question_id, correct_index). Returns concept -> (correct, total)."""
    out: dict[str, tuple[int, int]] = {}
    for concept_id, question_id, correct_index in items:
        right, total = out.get(concept_id, (0, 0))
        out[concept_id] = (right + (1 if answers.get(question_id) == correct_index else 0), total + 1)
    return out


def concept_score(correct: int, total: int) -> float:
    """Share of the knowledge that is NOT explained by blind guessing, 0..1."""
    if total <= 0:
        return 0.0
    raw = correct / total
    return round(max(0.0, (raw - GUESS_RATE) / (1 - GUESS_RATE)), 3)


def p_init_from_score(score: float, base_p_init: float) -> float:
    """base (never tested) .. P_INIT_CEILING (everything right). Existing BKT scale, no new model."""
    span = max(0.0, P_INIT_CEILING - base_p_init)
    return round(base_p_init + min(1.0, max(0.0, score)) * span, 3)


def estimate(order: Sequence[str], tested: dict[str, tuple[int, int]],
             base_p_init: float) -> list[ConceptResult]:
    """One result per concept of the course, in order. A concept that was not in the test takes
    the score of the nearest tested one (ties go to the LATER one: knowing an advanced concept
    implies knowing what leads to it)."""
    scores = {c: concept_score(*rt) for c, rt in tested.items() if rt[1] > 0 and c in order}
    positions = {c: i for i, c in enumerate(order)}
    anchors = sorted((positions[c], c) for c in scores)
    out: list[ConceptResult] = []
    for i, concept_id in enumerate(order):
        if concept_id in scores:
            right, total = tested[concept_id]
            score, is_tested = scores[concept_id], True
        elif anchors:
            _, near = min(anchors, key=lambda a: (abs(a[0] - i), -a[0]))
            right, total, score, is_tested = 0, 0, scores[near], False
        else:
            right, total, score, is_tested = 0, 0, 0.0, False
        out.append(ConceptResult(concept_id, is_tested, right, total, score,
                                 p_init_from_score(score, base_p_init)))
    return out


def level_of(results: Iterable[ConceptResult]) -> float:
    """Overall level 0..1 = mean score of the tested concepts."""
    scores = [r.score for r in results if r.tested]
    return round(sum(scores) / len(scores), 3) if scores else 0.0


def start_difficulty(score: float) -> float:
    """Difficulty of the first quiz question of a stage, from the student's score on it."""
    return round(START_EASIEST + START_SPAN * min(1.0, max(0.0, score)), 2)
