import random

from app.learning.bkt import BKTParams, update_mastery, update_mastery_weighted
from app.learning.placement import PlacementState, decide, lookahead, next_probe, record
from app.learning.quiz import QuizOutcome, QuizPolicy, evaluate_session
from app.learning.sm2 import ReviewState, quality_from_session, review
from app.learning.stages import StageStatus, compute_stages

P = BKTParams(p_init=0.2, p_learn=0.10, p_slip=0.10, p_guess=0.25)
POLICY = QuizPolicy(min_attempts=5, max_attempts=10, threshold=0.95)


def _pass_rate(acc, pool=8, trials=4000):
    rnd, ok = random.Random(7), 0
    for _ in range(trials):
        p = P.p_init
        for i in range(pool):
            p = update_mastery(p, rnd.random() < acc, P)
            if evaluate_session(p, i + 1, pool - i - 1, POLICY) == QuizOutcome.PASSED:
                ok += 1
                break
    return ok / trials


def test_guessing_rarely_passes_and_good_students_usually_do():
    assert _pass_rate(0.25) < 0.05
    assert _pass_rate(0.9) > 0.9


def test_three_correct_is_no_longer_mastery():
    p = P.p_init
    for _ in range(3):
        p = update_mastery(p, True, P)
    assert p < 0.95


def test_repeated_question_moves_less():
    full = update_mastery_weighted(0.4, True, P, 1.0)
    half = update_mastery_weighted(0.4, True, P, 0.5)
    assert 0.4 < half < full


def test_review_mistake_does_not_relock_downstream_stages():
    order = ["a", "b"]
    low_p = {"a": 0.93}  # after one wrong answer in a review
    st = {s.concept_id: s.status for s in compute_stages(
        order, {}, low_p, {"a": 9}, {"a": 8, "b": 8}, 0.95, 5, mastered={"a"})}
    assert st["a"] == StageStatus.MASTERED and st["b"] == StageStatus.AVAILABLE
    # old behaviour (no sticky flag) would lock b again
    st = {s.concept_id: s.status for s in compute_stages(
        order, {}, low_p, {"a": 9}, {"a": 8, "b": 8}, 0.95, 5)}
    assert st["b"] == StageStatus.LOCKED


def test_sm2_once_per_session_does_not_explode_interval():
    s = review(ReviewState(), quality_from_session(5, 5, True))
    assert (s.repetitions, s.interval_days) == (1, 1)   # was ~95 days after 5 answers


def test_failed_session_resets_review():
    s = review(ReviewState(2.5, 6, 2), quality_from_session(2, 6, False))
    assert s.repetitions == 0 and s.interval_days == 1


def test_placement_finds_frontier_in_few_questions():
    order = [f"c{i}" for i in range(16)]
    knows_up_to = 9                      # knows c0..c8
    st, asked = PlacementState(order), 0
    while (cid := next_probe(st)) is not None:
        assert set(lookahead(st)) <= set(order)
        record(st, cid, order.index(cid) < knows_up_to)
        asked += 1
    assert asked <= 6
    res = decide(st)
    assert max(res.priors.values()) <= 0.9
    assert 0 < len(res.placed_out) <= knows_up_to                # never beyond what they know
    assert len(res.placed_out) < len(order)                      # never the whole course


def test_lucky_guess_is_caught_by_the_confirmation_question():
    order = [f"c{i}" for i in range(16)]
    st = PlacementState(order)
    mid = next_probe(st)
    record(st, mid, True)                              # lucky guess on the middle concept
    while (cid := next_probe(st)) is not None:
        if cid == mid:
            record(st, cid, False)                     # confirmation fails: it was a guess
        else:
            record(st, cid, False)                     # and the student knows nothing else
    assert decide(st).placed_out == ()


# ------------------------------------------------------------------ difficulty & review
from app.learning.difficulty import effective_difficulty, staircase_target   # noqa: E402
from app.learning.quiz import evaluate_review                                # noqa: E402


def test_staircase_goes_up_after_two_right_and_down_after_a_wrong():
    assert staircase_target(0.5, []) == 0.5
    assert staircase_target(0.5, [True]) == 0.5
    assert staircase_target(0.5, [True, True]) == 0.7
    assert staircase_target(0.5, [True, True, False]) == 0.5
    assert staircase_target(0.1, [False, False]) == 0.1            # floor
    assert staircase_target(0.9, [True] * 6) == 0.9                # ceiling


def test_difficulty_is_calibrated_only_after_20_real_attempts():
    assert effective_difficulty(0.3, 19, 0) == 0.3
    assert effective_difficulty(0.3, 20, 4) > 0.3                  # mostly wrong -> harder
    assert effective_difficulty(0.7, 20, 20) < 0.7                 # always right -> easier
    assert 0.05 <= effective_difficulty(0.5, 1000, 0) <= 0.95


def test_review_is_three_questions_and_two_right_passes():
    assert evaluate_review(1, 1, 5) == QuizOutcome.CONTINUE
    assert evaluate_review(2, 3, 5) == QuizOutcome.PASSED
    assert evaluate_review(3, 3, 5) == QuizOutcome.PASSED
    assert evaluate_review(1, 3, 5) == QuizOutcome.FAILED
    assert evaluate_review(1, 2, 0) == QuizOutcome.FAILED          # pool ran out
