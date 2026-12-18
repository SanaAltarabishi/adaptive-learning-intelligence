from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.learning.placement import (
    ConceptSupply,
    decide_readiness,
    estimate,
    grade,
    level_of,
    p_init_from_score,
    pick_questions,
    question_problems,
    select_concepts,
    start_difficulty,
)
from app.learning.placement_service import PlacementService

# ------------------------------------------------------------------ pure logic


def test_selection_spreads_over_the_order_and_is_deterministic():
    order = [f"c{i}" for i in range(30)]
    chosen = select_concepts(order)
    assert len(chosen) == 10 and chosen[0] == "c0" and chosen[-1] == "c29"
    assert chosen == sorted(chosen, key=order.index) == select_concepts(order)
    assert len(set(chosen)) == 10
    assert select_concepts(order[:6]) == order[:6]       # small course: everything is tested
    assert select_concepts(order[:3]) == []              # too small: no test at all


def test_question_validation():
    ok = dict(stem="What does a for loop repeat?", options=["a block", "a file", "a name"],
              correct_index=0)
    assert question_problems(**ok) == []
    assert "bad_correct_index" in question_problems(**{**ok, "correct_index": 3})
    assert "duplicate_options" in question_problems(**{**ok, "options": ["x", "X", "y"]})
    assert "bad_options" in question_problems(**{**ok, "options": ["x", "", "y"]})
    assert "stem_too_short" in question_problems(**{**ok, "stem": "Why?"})


def test_two_questions_per_concept_easiest_and_hardest():
    qs = [SimpleNamespace(id=f"q{i}", difficulty=d) for i, d in enumerate([0.5, 0.3, 0.7, 0.5])]
    picked = pick_questions(qs)
    assert [q.difficulty for q in picked] == [0.3, 0.7]
    assert [q.id for q in pick_questions(list(reversed(qs)))] == [q.id for q in picked]
    assert len(pick_questions(qs[:1])) == 1


def test_readiness_rules():
    assert decide_readiness([]) == "none"
    assert decide_readiness([ConceptSupply("a", 2, False), ConceptSupply("b", 2, False)]) == "ready"
    assert decide_readiness([ConceptSupply("a", 1, False)]) == "ready"      # all it could produce
    assert decide_readiness([ConceptSupply("a", 2, False), ConceptSupply("b", 1, True)]) == "waiting"
    assert decide_readiness([ConceptSupply("a", 2, False), ConceptSupply("b", 0, True)]) == "waiting"
    assert decide_readiness([ConceptSupply("a", 2, False), ConceptSupply("b", 0, False)]) == "failed"


def test_concept_level_proficiency_is_per_concept_and_reproducible():
    order = ["a", "b", "c", "d", "e"]
    tested = {"a": (2, 2), "c": (1, 2), "e": (0, 2)}
    res = {r.concept_id: r for r in estimate(order, tested, 0.2)}
    assert res["a"].score == 1.0 and res["a"].p_init == 0.5     # everything right: ceiling
    assert res["c"].score == 0.333 and 0.2 < res["c"].p_init < 0.5
    assert res["e"].score == 0.0 and res["e"].p_init == 0.2     # nothing right: default
    assert res["b"].tested is False and res["b"].score == res["c"].score   # tie -> later (c)
    assert res["d"].score == res["e"].score
    assert estimate(order, tested, 0.2) == estimate(order, tested, 0.2)
    assert level_of(res.values()) == round((1.0 + 0.333 + 0.0) / 3, 3)
    assert start_difficulty(0.0) == 0.3 and start_difficulty(1.0) == 0.7
    assert p_init_from_score(1.0, 0.6) == 0.6                   # never lowers a higher default


def test_grading_counts_per_concept():
    items = [("a", "q1", 0), ("a", "q2", 1), ("b", "q3", 2)]
    assert grade(items, {"q1": 0, "q2": 0, "q3": 2}) == {"a": (1, 2), "b": (1, 1)}
    assert grade(items, {}) == {"a": (0, 2), "b": (0, 1)}


# ------------------------------------------------------------------ service
COURSE, ME = "course", "me"
IDS = [f"c{i}" for i in range(6)]


@dataclass
class Q:
    id: str
    concept_id: str
    stem: str
    options: list
    correct_index: int
    difficulty: float
    explanation: str | None = "because"


class FakeLearning:
    def __init__(self, progress=False):
        self.progress = progress
        self.q = {f"{c}-q{k}": Q(f"{c}-q{k}", c, "A reasonable question?", ["a", "b", "c", "d"],
                                 1, 0.3 + 0.4 * k) for c in IDS for k in range(2)}

    def owns_course(self, user, course):
        return user == ME and course == COURSE

    def concepts(self, course_id):
        return [{"id": c, "name": c.upper(), "description": None, "content_status": "pending"}
                for c in IDS]

    def prerequisites(self, course_id):
        return {c: ([IDS[i - 1]] if i else []) for i, c in enumerate(IDS)}

    def has_progress(self, user, course):
        return self.progress

    def questions_by_ids(self, ids):
        return [self.q[i] for i in ids if i in self.q]


class FakeContent:
    def __init__(self, status="ready"):
        self.status, self.statuses, self.saved = status, [], None
        self.finalized = 0

    def course_status(self, course_id):
        return {"status": self.status}

    def set_course_status(self, course_id, status, detail):
        self.status = status

    def set_concept_status(self, cid, status, err=None):
        self.statuses.append((cid, status))

    def save_placement_concepts(self, course_id, ids):
        self.saved = self.saved or list(ids)
        return self.saved

    def concepts_missing_probe_questions(self, ids, need):
        return list(ids)

    def finalize_course_readiness(self, course_id, summary=None):
        self.finalized += 1
        return "waiting"


class FakeJobs:
    def __init__(self):
        self.concepts, self.probes = [], []

    def enqueue_concept(self, cid, priority=0):
        self.concepts.append(cid)

    def enqueue_placement_probe(self, cid, priority=0):
        self.probes.append(cid)


class FakePlacements:
    def __init__(self, items=True):
        self.rows, self.results_rows, self.submits = {}, [], 0
        self._items = [{"position": i, "concept_id": c, "question_id": f"{c}-q{k}"}
                       for i, (c, k) in enumerate((c, k) for c in IDS for k in range(2))] if items else []

    def items(self, course_id):
        return self._items

    def latest(self, u, c):
        rows = [r for r in self.rows.values() if r["user_id"] == u and r["course_id"] == c]
        return rows[-1] if rows else None

    def has_active(self, u, c):
        return any(r["status"] == "active" for r in self.rows.values()
                   if r["user_id"] == u and r["course_id"] == c)

    def get(self, sid):
        return self.rows.get(sid)

    def create(self, u, c, state):
        ex = self.latest(u, c)
        if ex:
            return ex
        sid = f"s{len(self.rows)}"
        self.rows[sid] = {"id": sid, "user_id": u, "course_id": c, "status": "active",
                          "state": state, "version": 0, "level": None}
        return self.rows[sid]

    def submit(self, sid, user, course, state, level, results, expected):
        r = self.rows[sid]
        if r["version"] != expected or r["status"] != "active":
            raise ConflictError("already submitted")
        r.update(state=state, level=level, status="done", version=expected + 1)
        self.results_rows = [
            {"concept_id": x.concept_id, "name": x.concept_id.upper(), "tested": x.tested,
             "correct": x.correct, "total": x.total, "score": x.score, "p_init": x.p_init}
            for x in results]
        self.submits += 1

    def results(self, user, course):
        return self.results_rows

    def skip(self, u, c):
        pass


def service(progress=False, items=True, status="ready"):
    learning, content, jobs, placements = (
        FakeLearning(progress), FakeContent(status), FakeJobs(), FakePlacements(items))
    svc = PlacementService(placements, learning, content, jobs, get_settings())
    return svc, learning, content, jobs, placements


def correct_answers(learning, session_questions, wrong=()):
    return [{"question_id": q["id"],
             "selected_index": 0 if q["id"] in wrong else learning.q[q["id"]].correct_index}
            for q in session_questions]


def test_status_reflects_a_prepared_test():
    svc, *_ = service()
    assert svc.status(ME, COURSE) == {"state": "not_started", "max_questions": 12, "session_id": None}
    assert service(progress=True)[0].status(ME, COURSE)["state"] == "unavailable"
    assert service(status="processing")[0].status(ME, COURSE)["state"] == "unavailable"


def test_course_without_a_stored_test_is_prepared_not_served():
    svc, _, content, jobs, _ = service(items=False)
    assert svc.status(ME, COURSE)["state"] == "preparing"
    assert jobs.probes == [f"c{i}" for i in range(6)] and content.finalized == 1
    assert content.status == "processing"
    assert svc.status(ME, COURSE)["state"] == "unavailable"     # no second wave of jobs
    assert len(jobs.probes) == 6


def test_start_serves_the_complete_test_without_answers_and_without_generation():
    svc, learning, _, jobs, _ = service()
    started = svc.start(ME, COURSE)
    assert started["state"] == "active" and started["max_questions"] == 12
    assert svc.start(ME, COURSE)["session_id"] == started["session_id"]   # double tap
    test = svc.test(ME, started["session_id"])
    assert len(test["questions"]) == 12 and test["result"] is None
    assert all(set(q) == {"id", "stem", "options", "concept"} for q in test["questions"])
    assert jobs.probes == [] and jobs.concepts == []             # nothing generated while taking it


def test_submit_scores_each_concept_persists_and_starts_stage_one_only():
    svc, learning, _, jobs, placements = service()
    sid = svc.start(ME, COURSE)["session_id"]
    qs = svc.test(ME, sid)["questions"]
    wrong = {q["id"] for q in qs if q["concept"] in ("C3", "C4", "C5")}
    result = svc.submit(ME, sid, correct_answers(learning, qs, wrong))
    assert result["correct"] == 6 and result["total"] == 12 and result["level"] == 0.5
    by_name = {c["name"]: c for c in result["concepts"]}
    assert by_name["C0"]["score"] == 1.0 and by_name["C3"]["score"] == 0.0
    assert placements.rows[sid]["status"] == "done" and placements.submits == 1
    assert jobs.concepts == ["c0"] and jobs.probes == []         # stage 1 only, no probes


def test_duplicate_and_concurrent_submits_give_one_result():
    svc, learning, _, jobs, placements = service()
    sid = svc.start(ME, COURSE)["session_id"]
    answers = correct_answers(learning, svc.test(ME, sid)["questions"])
    first = svc.submit(ME, sid, answers)
    assert svc.submit(ME, sid, answers) == first and placements.submits == 1
    assert jobs.concepts == ["c0"]                                # stage 1 queued once

    svc2, learning2, _, _, placements2 = service()
    sid2 = svc2.start(ME, COURSE)["session_id"]
    answers2 = correct_answers(learning2, svc2.test(ME, sid2)["questions"])
    stale = dict(placements2.rows[sid2])                          # request B read the row before A
    svc2.submit(ME, sid2, answers2)
    placements2.rows[sid2]["status"] = "done"
    original_get = placements2.get
    placements2.get = lambda s: stale if not getattr(placements2, "_seen", False) and not setattr(
        placements2, "_seen", True) else original_get(s)
    assert svc2.submit(ME, sid2, answers2)["total"] == 12


def test_submit_rejects_incomplete_foreign_and_bad_answers():
    svc, learning, *_ = service()
    sid = svc.start(ME, COURSE)["session_id"]
    answers = correct_answers(learning, svc.test(ME, sid)["questions"])
    with pytest.raises(ValidationFailed):
        svc.submit(ME, sid, answers[:-1])                         # one unanswered
    with pytest.raises(ValidationFailed):
        svc.submit(ME, sid, answers + [{"question_id": "other-course-q", "selected_index": 0}])
    with pytest.raises(ValidationFailed):
        svc.submit(ME, sid, [{**answers[0], "selected_index": 9}, *answers[1:]])


def test_a_quarantined_question_does_not_block_the_test():
    svc, learning, *_ = service()
    sid = svc.start(ME, COURSE)["session_id"]
    qs = svc.test(ME, sid)["questions"]
    del learning.q["c0-q0"]                                       # reported + quarantined meanwhile
    result = svc.submit(ME, sid, correct_answers(learning, [q for q in qs if q["id"] != "c0-q0"]))
    assert result["total"] == 11


def test_other_users_get_not_found_everywhere():
    svc, *_ = service()
    sid = svc.start(ME, COURSE)["session_id"]
    for call in (lambda: svc.status("intruder", COURSE), lambda: svc.start("intruder", COURSE),
                 lambda: svc.skip("intruder", COURSE), lambda: svc.test("intruder", sid),
                 lambda: svc.submit("intruder", sid, [])):
        with pytest.raises(NotFoundError):
            call()
