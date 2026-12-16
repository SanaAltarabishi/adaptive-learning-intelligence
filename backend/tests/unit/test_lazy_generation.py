import asyncio
from types import SimpleNamespace
from dataclasses import dataclass

import numpy as np

from app.ai.content.concept_generator import ConceptGenerator
from app.ai.content.concept_linker import assign_chunks
from app.learning.service import LearningService, StageView
from app.learning.stages import StageStatus, compute_stages, effective_prereqs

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
    assert [s for s, _ in repo.status] == ["generating", "ready"]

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


