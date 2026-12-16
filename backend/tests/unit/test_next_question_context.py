"""next_question uses ONE repository call and keeps its behaviour."""
import pytest

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError
from app.learning.service import LearningService
from app.repositories.learning_repo import LearningRepo, QuestionRow


def q(i, d):
    return QuestionRow(i, "k", f"stem {i}", ["a", "b", "c", "d"], 0, d, None)


class Repo:
    calls = 0

    def next_question_context(self, user_id, session_id):
        Repo.calls += 1
        return {"session": {"concept_id": "k", "start_p": 0.2}, "asked": {"q1"}, "outcomes": [True],
                "questions": [q("q1", 0.3), q("q2", 0.3), q("q3", 0.8)], "seen": {"q2"}}

    def __getattr__(self, name):  # any other query would be a regression
        raise AssertionError(f"extra repository call: {name}")


class Quiz:
    def __getattr__(self, name):
        raise AssertionError(f"extra quiz call: {name}")


def test_next_question_needs_a_single_repository_call_and_prefers_unseen():
    Repo.calls = 0
    step = LearningService(Repo(), Quiz(), get_settings()).next_question("u", "s")
    assert Repo.calls == 1
    assert step.outcome == "continue" and step.question.id == "q3"  # q1 asked, q2 seen


class _Cur:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _Pool:
    def __init__(self, row):
        self.row = row

    def connection(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, sql, params=None):
        assert params["uid"] == "u"  # the session is looked up scoped to its owner
        return _Cur(self.row)


def test_context_not_found_and_finished():
    with pytest.raises(NotFoundError):
        LearningRepo(_Pool({"session": None})).next_question_context("u", "s")
    with pytest.raises(ConflictError):
        LearningRepo(_Pool({"session": {"status": "passed"}})).next_question_context("u", "s")



def test_start_quiz_uses_placement_only_for_difficulty_and_never_for_mastery():
    from app.learning.service import StageView

    class R:
        def concept_info(self, cid):
            return type("I", (), {"course_id": "c"})()

        def stage_map_bundle(self, user, course):
            return {"course": {"status": "ready"}, "concepts": [
                {"id": "a", "name": "A", "description": None, "order_index": 0, "content_status": "ready"},
                {"id": "b", "name": "B", "description": None, "order_index": 1, "content_status": "ready"}],
                "prerequisites": {"a": [], "b": ["a"]}, "mastery": {}, "mastered": set(),
                "question_counts": {"a": 8, "b": 8}, "due": [], "has_active_placement": False}

        def placement_estimate(self, user, cid):
            return 1.0, 0.5   # (score, p_init) of this concept in the level test

    class Q:
        def active_session(self, *a):
            return None

        def create_session(self, user, cid, p, kind):
            return {"p": p, "kind": kind}

    svc = LearningService(R(), Q(), get_settings())
    assert svc.start_quiz("u", "a") == {"p": 0.7, "kind": "quiz"}   # score 1.0 starts at 0.7
    with pytest.raises(Exception):                                  # stage b is still LOCKED
        svc.start_quiz("u", "b")
