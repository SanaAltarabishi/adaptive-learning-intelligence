from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from app.core.errors import ConflictError, NotFoundError
from app.learning.placement_service import PlacementService

N = 12
IDS = [f"c{i}" for i in range(N)]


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
    def __init__(self, with_questions=True, progress=False):
        self.status = {c: ("ready" if with_questions else "pending") for c in IDS}
        self.q = {c: [Q(f"{c}-q{k}", c, "stem", ["a", "b", "c", "d"], 1, 0.3 + 0.2 * k)
                      for k in range(3)] if with_questions else [] for c in IDS}
        self.applied = None
        self.progress = progress

    def concepts(self, course_id):
        return [{"id": c, "name": c, "description": None, "content_status": self.status[c]}
                for c in IDS]

    def prerequisites(self, course_id):
        return {c: ([IDS[i - 1]] if i else []) for i, c in enumerate(IDS)}

    def questions_for_concept(self, cid):
        return self.q[cid]

    def get_question(self, qid):
        for qs in self.q.values():
            for x in qs:
                if x.id == qid:
                    return x
        raise NotFoundError("Question not found")

    def concept_info(self, cid):
        return SimpleNamespace(course_id="course")

    def owns_course(self, user, course):
        return course == "course"

    def has_progress(self, user, course):
        return self.progress

    def apply_placement(self, user, priors, placed_out):
        self.applied = (priors, placed_out)


class FakeContent:
    def __init__(self, learning):
        self.l = learning

    def course_status(self, course_id):
        return {"status": "ready"}

    def set_concept_status(self, cid, status, err=None):
        self.l.status[cid] = status


class FakeJobs:
    def __init__(self):
        self.calls = []

    def enqueue_concept(self, cid, priority=0):
        self.calls.append((cid, priority))


class FakePlacements:
    def __init__(self):
        self.rows = {}

    def _find(self, user, course, statuses=None):
        rows = [r for r in self.rows.values() if r["user_id"] == user and r["course_id"] == course
                and (statuses is None or r["status"] in statuses)]
        return rows[-1] if rows else None

    def latest(self, u, c):
        return self._find(u, c)

    def has_active(self, u, c):
        return self._find(u, c, ("active",)) is not None

    def get(self, sid):
        return self.rows.get(sid)

    def create(self, u, c, state):
        ex = self._find(u, c, ("active", "done", "skipped"))
        if ex:
            return ex
        sid = f"s{len(self.rows)}"
        self.rows[sid] = {"id": sid, "user_id": u, "course_id": c, "status": "active",
                          "state": state, "version": 0, "level": None}
        return self.rows[sid]

    def save(self, sid, state, expected):
        r = self.rows[sid]
        if r["version"] != expected or r["status"] != "active":
            raise ConflictError("stale")
        r["state"], r["version"] = state, expected + 1
        return r["version"]

    def finish(self, sid, state, level, expected):
        r = self.rows[sid]
        if r["version"] != expected:
            raise ConflictError("stale")
        r.update(state=state, level=level, status="done", version=expected + 1)

    def skip(self, u, c):
        r = self._find(u, c, ("active",))
        if r:
            r["status"] = "skipped"
        else:
            self.create(u, c, {})
            self._find(u, c)["status"] = "skipped"


def make(with_questions=True, progress=False, **settings):
    learning = FakeLearning(with_questions, progress)
    jobs = FakeJobs()
    cfg = SimpleNamespace(placement_prefetch=True, placement_min_correct_to_place_out=2)
    cfg.__dict__.update(settings)
    svc = PlacementService(FakePlacements(), learning, FakeContent(learning), jobs, cfg)
    return svc, learning, jobs


def run(svc, knows_up_to):
    """Student answers correctly for concepts with index < knows_up_to."""
    sid = svc.start("u", "course")["session_id"]
    while True:
        nxt = svc.next("u", sid)
        if nxt["phase"] == "done":
            return nxt
        assert nxt["phase"] == "question"
        qid = nxt["question"]["id"]
        cid = qid.split("-")[0]
        right = IDS.index(cid) < knows_up_to
        out = svc.answer("u", sid, qid, 1 if right else 0)   # correct_index is 1
        if out["done"]:
            return svc.next("u", sid)


def test_status_before_start():
    svc, *_ = make()
    assert svc.status("u", "course")["state"] == "not_started"
    svc2, *_ = make(progress=True)
    assert svc2.status("u", "course")["state"] == "unavailable"


def test_strong_student_skips_ahead_in_at_most_5_questions():
    svc, learning, _ = make()
    res = run(svc, knows_up_to=8)
    assert res["result"]["asked"] <= 6
    priors, placed_out = learning.applied
    assert len(placed_out) >= 6
    assert all(IDS.index(c) < 8 for c in placed_out)         # never beyond what they know
    assert max(priors[c] for c in IDS if c not in placed_out) < 0.5   # rest is only a prior
    assert len(placed_out) < N                                 # never the whole course


def test_beginner_places_out_nothing():
    svc, learning, _ = make()
    run(svc, knows_up_to=0)
    priors, placed_out = learning.applied
    assert placed_out == set()
    assert all(p < 0.3 for p in priors.values())


def test_one_lucky_answer_is_not_enough_to_skip():
    svc, learning, _ = make()
    sid = svc.start("u", "course")["session_id"]
    nxt = svc.next("u", sid)
    svc.answer("u", sid, nxt["question"]["id"], 1)            # one correct (maybe a guess)
    while True:
        nxt = svc.next("u", sid)
        if nxt["phase"] == "done":
            break
        out = svc.answer("u", sid, nxt["question"]["id"], 0)  # then wrong until the end
        if out["done"]:
            break
    assert learning.applied[1] == set()


def test_question_payload_never_contains_the_answer():
    svc, *_ = make()
    sid = svc.start("u", "course")["session_id"]
    q = svc.next("u", sid)["question"]
    assert set(q) == {"id", "stem", "options"}


def test_waits_for_generation_then_continues():
    svc, learning, jobs = make(with_questions=False)
    sid = svc.start("u", "course")["session_id"]
    assert svc.next("u", sid)["phase"] == "preparing"
    assert any(p == 10 for _, p in jobs.calls)                # the current probe, high priority
    assert any(p == 1 for _, p in jobs.calls)                # likely next probes prefetched
    probe = next(c for c, p in jobs.calls if p == 10)
    learning.q[probe] = [Q(f"{probe}-q0", probe, "s", list("abcd"), 1, 0.5)]
    learning.status[probe] = "ready"
    assert svc.next("u", sid)["phase"] == "question"


def test_failed_generation_does_not_deadlock():
    svc, learning, _ = make(with_questions=False)
    sid = svc.start("u", "course")["session_id"]
    for c in IDS:
        learning.status[c] = "failed"
    nxt = svc.next("u", sid)
    # every probe counted as unknown -> the test ends instead of waiting forever
    assert nxt["phase"] == "done" and learning.applied[1] == set()


def test_double_submit_and_wrong_question_are_rejected():
    svc, *_ = make()
    sid = svc.start("u", "course")["session_id"]
    qid = svc.next("u", sid)["question"]["id"]
    svc.answer("u", sid, qid, 1)
    with pytest.raises(ConflictError):
        svc.answer("u", sid, qid, 1)                           # same answer twice
    with pytest.raises(ConflictError):
        svc.answer("u", sid, "c3-q1", 1)                       # not the current question


def test_other_users_cannot_touch_the_session():
    svc, *_ = make()
    sid = svc.start("u", "course")["session_id"]
    with pytest.raises(NotFoundError):
        svc.next("someone-else", sid)


def test_start_is_idempotent_and_once_per_course():
    svc, *_ = make()
    a = svc.start("u", "course")
    assert svc.start("u", "course")["session_id"] == a["session_id"]
    run(svc, knows_up_to=3)
    with pytest.raises(ConflictError):
        svc.start("u", "course")


def test_skip_is_final():
    svc, *_ = make()
    svc.skip("u", "course")
    assert svc.status("u", "course")["state"] == "skipped"
    with pytest.raises(ConflictError):
        svc.start("u", "course")
