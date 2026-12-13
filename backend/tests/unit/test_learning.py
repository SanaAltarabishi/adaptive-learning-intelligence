import pytest

from app.learning.bkt import BKTParams, update_mastery
from app.learning.decisions import ActionType, choose_next, pick_question
from app.learning.graph import CycleDetected, topological_order
from app.learning.path import build_path
from app.learning.sm2 import ReviewState, quality_from_outcome, review

P = BKTParams()


def test_bkt_correct_increases_wrong_decreases():
    assert update_mastery(0.3, True, P) > 0.3
    assert update_mastery(0.5, False, P) < update_mastery(0.5, True, P)


def test_bkt_converges_to_mastery():
    p = P.p_init
    for _ in range(10):
        p = update_mastery(p, True, P)
    assert p > 0.95


def test_bkt_bounds_and_validation():
    for c in (True, False):
        assert 0 <= update_mastery(0.0, c, P) <= 1
        assert 0 <= update_mastery(1.0, c, P) <= 1
    with pytest.raises(ValueError):
        BKTParams(p_slip=0.6, p_guess=0.5)


def test_sm2_sequence():
    s = ReviewState()
    s = review(s, 5); assert (s.repetitions, s.interval_days) == (1, 1)
    s = review(s, 5); assert (s.repetitions, s.interval_days) == (2, 6)
    s = review(s, 5); assert s.interval_days == 16


def test_sm2_failure_resets_and_floor():
    s = ReviewState(easiness=1.31, interval_days=10, repetitions=4)
    s = review(s, 0)
    assert s.repetitions == 0 and s.interval_days == 1 and s.easiness >= 1.3
    with pytest.raises(ValueError):
        review(s, 6)


def test_quality_mapping():
    assert quality_from_outcome(True, 0.2) == 5
    assert quality_from_outcome(False, 0.9) == 1


def test_topological_order_and_cycle():
    order = topological_order({"b": ["a"], "c": ["b"]})
    assert order.index("a") < order.index("b") < order.index("c")
    with pytest.raises(CycleDetected):
        topological_order({"a": ["b"], "b": ["a"]})


def test_path_blocks_until_prereqs_mastered():
    prereqs = {"b": ["a"], "a": []}
    path = build_path(prereqs, {"a": 0.4})
    assert [i.concept_id for i in path] == ["a", "b"]
    assert path[0].ready and not path[1].ready
    path = build_path(prereqs, {"a": 0.99})
    assert [i.concept_id for i in path] == ["b"] and path[0].ready


def test_decisions():
    path = build_path({"b": ["a"], "a": []}, {})
    assert choose_next(path, ["x"], set()).type == ActionType.REVIEW
    assert choose_next(path, [], set()).type == ActionType.DIAGNOSE
    assert choose_next(path, [], {"a"}).type == ActionType.LEARN
    assert choose_next([], [], set()).type == ActionType.DONE
    assert pick_question([("q1", 0.2), ("q2", 0.55)], 0.5) == "q2"
    assert pick_question([], 0.5) is None
