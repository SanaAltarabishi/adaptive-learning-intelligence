import asyncio
from types import SimpleNamespace
from dataclasses import dataclass

import numpy as np

from app.ai.content.concept_generator import ConceptGenerator
from app.ai.content.course_builder import assign_chunks
from app.learning.service import LearningService, StageView
from app.learning.rules import StageStatus, compute_stages, effective_prereqs

ORDER = ["a", "b", "c", "d"]


def stages(prereqs, mastery=None, counts=None):
    counts = counts if counts is not None else {k: 5 for k in ORDER}
    return {s.concept_id: s.status for s in
            compute_stages(ORDER, prereqs, mastery or {}, {}, counts, 0.95, 4)}


def test_no_declared_prerequisites_still_gives_a_locked_roadmap():
    st = stages({})
    assert st["a"] == StageStatus.AVAILABLE
    assert [st[c] for c in "bcd"] == [StageStatus.LOCKED] * 3


def test_prerequisite_without_questions_blocks_instead_of_unlocking():
    st = stages({}, mastery={"a": 0.99}, counts={"a": 5, "b": 0, "c": 5, "d": 5})
    assert st["b"] == StageStatus.PREPARING
    assert st["c"] == StageStatus.LOCKED  # old code unlocked it


def test_diamond_needs_all_prerequisites():
    st = stages({"c": ["a"], "d": ["b", "c"]}, mastery={"a": 0.99})
    assert st["b"] == StageStatus.AVAILABLE and st["c"] == StageStatus.AVAILABLE
    assert st["d"] == StageStatus.LOCKED


def test_forward_pointing_prerequisite_does_not_crash_or_cycle():
    eff = effective_prereqs(ORDER, {"a": ["c"]})
    assert set(eff) == set(ORDER)


def test_every_concept_gets_a_chunk():
    rng = np.random.default_rng(0)
    cv = {f"c{i}": rng.normal(size=8) for i in range(4)}
    chunks = {f"k{i}": cv["c0"] + rng.normal(size=8) * 0.05 for i in range(6)}
    assert set(assign_chunks(chunks, cv, ensure_coverage=False).values()) == {"c0"}
    assert set(assign_chunks(chunks, cv).values()) == set(cv)


class FakeLearningRepo:
    def prerequisites(self, course_id):
        return {}


def view(cid, status, content="pending"):
    return StageView(cid, cid, None, status, 0.0, 0, False, content)


def test_content_requests_are_one_step_ahead_only():
    svc = LearningService.__new__(LearningService)
    svc._repo = FakeLearningRepo()
    svc._s = SimpleNamespace(stage_prefetch_limit=2)
    views = [view("a", "mastered", "ready"), view("b", "preparing"),
             view("c", "locked"), view("d", "locked")]
    urgent, ahead = svc.content_requests("course", views)
    assert urgent == ["b"]
    # PREPARING is deliberately not an "open" state in content_requests, so nothing is
    # prefetched while b is still preparing. Enable it there to get ["c"] (faster, more waste).
    assert ahead == []


def test_failed_concept_is_not_retried_automatically():
    svc = LearningService.__new__(LearningService)
    svc._repo = FakeLearningRepo()
    svc._s = SimpleNamespace(stage_prefetch_limit=2)
    urgent, ahead = svc.content_requests("c", [view("a", "preparing", "failed")])
    assert urgent == [] and ahead == []


@dataclass
class Report:
    exhaustion_reason: str | None = None
    stop_reason: str | None = None


class FakeRepo:
    def __init__(self, have):
        self.have, self.status = have, []

    def concept_course_and_name(self, cid):
        return {"id": cid, "course_id": "x", "name": "Loops", "description": "d"}

    def set_concept_status(self, cid, status, error=None):
        self.status.append((status, error))

    def concept_chunks(self, cid):
        return [("k1", "A for loop repeats a block of code many times.")]

    def count_active(self, cid):
        return self.have


class FakePipeline:
    def __init__(self, raises=False):
        self.raises, self.stopped = raises, None

    async def generate_for_concept(self, *args, on_progress=None):
        if self.raises:
            raise RuntimeError("llm down")
        self.stopped = await on_progress()
        return Report()


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_generator_marks_ready_failed_and_records_exceptions():
    repo = FakeRepo(have=6)
    run(ConceptGenerator(FakePipeline(), repo, None, target=6, max_attempts=3,
                         time_budget_seconds=60, min_ready=4).generate("c1"))
    states = [s for s, _ in repo.status]
    assert states[0] == "generating" and states[-1] == "ready"  # may open early, never fail

    repo = FakeRepo(have=1)
    run(ConceptGenerator(FakePipeline(), repo, None, min_ready=4).generate("c1"))
    assert repo.status[-1][0] == "failed"

    repo = FakeRepo(have=0)
    try:
        run(ConceptGenerator(FakePipeline(raises=True), repo, None).generate("c1"))
    except RuntimeError:
        pass
    assert repo.status[-1][0] == "failed" and "llm down" in repo.status[-1][1]


def test_generator_budget_signal_stops_pipeline():
    repo, pipe = FakeRepo(have=5), FakePipeline()
    run(ConceptGenerator(pipe, repo, None, time_budget_seconds=0, min_ready=4).generate("c1"))
    assert pipe.stopped is True





def test_every_concept_gets_at_least_min_chunks():
    cv = {"c0": [1, 0, 0], "c1": [0, 1, 0], "c2": [0, 0, 1]}
    chunks = {f"k{i}": [1, 0.1 * i, 0.0] for i in range(6)}
    chunks["k6"] = [0, 1, 0]
    chunks["k7"] = [0, 0, 1]
    mapping = assign_chunks(chunks, cv, min_chunks=2)
    counts = {c: sum(1 for v in mapping.values() if v == c) for c in cv}
    assert min(counts.values()) >= 2 and sum(counts.values()) == 8


def test_plan_for_level_gives_experts_fewer_and_deeper_questions():
    from app.ai.content.concept_generator import plan_for_level

    assert plan_for_level(0.1, 8, 5) == (0.3, 8)
    assert plan_for_level(0.5, 8, 5) == (0.5, 7)
    assert plan_for_level(0.9, 8, 5) == (0.7, 5)


def test_roadmap_prepares_the_fixed_level_test_when_one_is_offered():
    import asyncio
    from types import SimpleNamespace

    from app.ai.content.course_builder import CourseProcessor

    class Repo:
        def __init__(self, n):
            self.n, self.saved, self.statuses = n, None, []

        def set_concept_status(self, cid, status, err=None):
            self.statuses.append((cid, status))

        def concept_order(self, course_id):
            return [f"id{i}" for i in range(self.n)]

        def prerequisites(self, course_id):
            return {f"id{i}": [] for i in range(self.n)}

        def save_placement_concepts(self, course_id, ids):
            self.saved = self.saved or list(ids)
            return self.saved

        def concepts_missing_probe_questions(self, ids, need):
            return list(ids)

    class Jobs:
        def __init__(self):
            self.concepts, self.probes = [], []

        def enqueue_concept(self, cid, priority=0):
            self.concepts.append(cid)

        def enqueue_placement_probe(self, cid, priority=0):
            self.probes.append(cid)

    def finish(n):
        proc = CourseProcessor.__new__(CourseProcessor)
        proc._repo, proc._jobs_repo = Repo(n), Jobs()
        drafts = [SimpleNamespace(name=f"n{i}", prerequisites=[]) for i in range(n)]
        ids = {f"n{i}": f"id{i}" for i in range(n)}
        asyncio.run(proc._finish_roadmap("course", drafts, ids))
        return proc._repo, proc._jobs_repo

    (repo6, many), (_, few) = finish(6), finish(3)
    assert many.concepts == [] and many.probes == [f"id{i}" for i in range(6)]  # whole test queued
    assert few.concepts == ["id0"] and few.probes == []   # too small for a test: start now

    repo20, many20 = finish(20)
    assert len(many20.probes) == 10 and repo20.saved == many20.probes  # 10 spread concepts


def test_course_becomes_ready_only_when_the_repo_says_so():
    import asyncio

    from app.ai.content.course_builder import CourseProcessor

    class Repo:
        def __init__(self, decision):
            self.decision, self.direct = decision, []

        def set_course_status(self, cid, status, detail):
            self.direct.append(status)

        def finalize_course_readiness(self, cid, summary):
            return self.decision

    for decision in ("ready", "waiting", "failed"):
        proc = CourseProcessor.__new__(CourseProcessor)
        proc._repo, proc._jobs_repo = Repo(decision), object()
        assert asyncio.run(proc._settle("c", "6 concepts")) == decision
        assert proc._repo.direct == []          # never marked ready behind the repo's back
    proc = CourseProcessor.__new__(CourseProcessor)
    proc._repo, proc._jobs_repo = Repo("x"), None   # no job queue: nothing to wait for
    assert asyncio.run(proc._settle("c", "s")) == "ready" and proc._repo.direct == ["ready"]


def test_a_stage_opens_as_soon_as_it_has_enough_questions_and_stays_open_on_error():
    class Pipe(FakePipeline):
        async def generate_for_concept(self, *a, on_progress=None, **k):
            await on_progress()                     # enough questions already: opens now
            raise RuntimeError("llm down later")

    repo = FakeRepo(have=6)
    try:
        run(ConceptGenerator(Pipe(), repo, None, min_ready=4).generate("c1"))
    except RuntimeError:
        pass
    assert [s for s, _ in repo.status] == ["generating", "ready"]   # never flipped to failed
