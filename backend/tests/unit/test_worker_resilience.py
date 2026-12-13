import asyncio
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace

import pytest
from psycopg import OperationalError
from psycopg_pool import PoolTimeout

from app import worker
from app.ai.content import processor as processor_module
from app.ai.content.processor import CourseProcessor
from app.ai.content.question_pipeline import ChunkText, PipelineReport, QuestionPipeline
from app.core.errors import LLMUnavailableError
from app.repositories.jobs_repo import JobsRepo


class StopWorker(Exception):
    pass


@pytest.mark.parametrize(
    ("failing_poll_method", "error", "logged_type"),
    [
        ("requeue_stale", OperationalError("database unavailable"), "psycopg.OperationalError"),
        ("claim_next", PoolTimeout(1.0), "psycopg_pool.PoolTimeout"),
    ],
)
def test_worker_poll_error_does_not_stop_loop_and_resets_backoff(
    monkeypatch, caplog, failing_poll_method, error, logged_type
):
    class FakeJobs:
        def __init__(self):
            self.requeue_calls = 0
            self.claim_calls = 0

        def requeue_stale(self, minutes):
            self.requeue_calls += 1
            if failing_poll_method == "requeue_stale" and self.requeue_calls in (1, 3):
                raise error

        def claim_next(self):
            self.claim_calls += 1
            if failing_poll_method == "claim_next" and self.claim_calls in (1, 3):
                raise error

    jobs = FakeJobs()
    sleeps = []

    async def direct_to_thread(function, *args, **kwargs):
        return function(*args, **kwargs)

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) == 4:
            raise StopWorker

    async def no_close():
        return None

    monkeypatch.setattr(
        worker,
        "get_settings",
        lambda: SimpleNamespace(
            log_level="INFO",
            job_stale_minutes=30,
            worker_poll_seconds=0.25,
            job_max_attempts=3,
        ),
    )
    monkeypatch.setattr(worker, "setup_logging", lambda level: None)
    monkeypatch.setattr(worker, "get_jobs_repo", lambda: jobs)
    monkeypatch.setattr(worker, "get_generation_llm", lambda: None)
    monkeypatch.setattr(worker, "close_llm_providers", no_close)
    monkeypatch.setattr(worker.asyncio, "to_thread", direct_to_thread)
    monkeypatch.setattr(worker.asyncio, "sleep", fake_sleep)
    caplog.set_level("ERROR", logger="worker")

    with pytest.raises(StopWorker):
        asyncio.run(worker.main())

    assert sleeps == [2, 0.25, 2, 0.25]
    assert sum(logged_type in record.getMessage() for record in caplog.records) == 2
    assert jobs.requeue_calls == 4
    assert jobs.claim_calls == (2 if failing_poll_method == "requeue_stale" else 4)


class _InvalidDraftLLM:
    async def generate(self, system, user, json_mode=False):
        return "not valid json"


class _UnusedEmbedder:
    def embed_passages(self, texts):
        return [[1.0, 0.0] for _ in texts]


class _UnusedSink:
    def count_active(self, concept_id):
        return 0

    def active_stems(self, concept_id):
        return []

    def save_question(self, *args):
        raise AssertionError("Invalid drafts should not be saved")


def test_question_pipeline_calls_progress_after_each_attempt():
    pipeline = QuestionPipeline(
        _InvalidDraftLLM(),
        _UnusedEmbedder(),
        _UnusedSink(),
        quote_min_chars=5,
        dup_similarity=0.9,
        option_max_similarity=0.9,
    )
    progress_calls = []

    async def on_progress():
        progress_calls.append(True)

    asyncio.run(
        pipeline.generate_for_concept(
            "concept",
            "Concept",
            "Description",
            [ChunkText("chunk", "Source text")],
            target=1,
            max_attempts=3,
            on_progress=on_progress,
        )
    )

    assert len(progress_calls) == 3


@dataclass
class _Concept:
    name: str
    description: str
    prerequisites: list[str] = field(default_factory=list)


class _CourseRepo:
    def __init__(self):
        self.statuses = []

    def set_course_status(self, course_id, status, summary):
        self.statuses.append((status, summary))

    def course_outline_items(self, course_id):
        return ["outline"]

    def upsert_concept(self, course_id, name, description, order):
        return f"id-{name}"

    def add_prerequisite(self, concept_id, prerequisite_id):
        pass

    def prerequisites(self, course_id):
        return {}

    def chunk_embeddings(self, course_id):
        return []

    def assign_chunk_concepts(self, mapping):
        pass

    def concept_chunks(self, concept_id):
        return [("chunk", "source text")]


class _CourseEmbedder:
    def embed_passages(self, texts):
        return [[float(index + 1), 0.0] for index, _ in enumerate(texts)]


class _TouchRepo:
    def __init__(self):
        self.touched = []

    def touch(self, job_id):
        self.touched.append(job_id)


class _ConceptPipeline:
    def __init__(self, fail_all=False):
        self.fail_all = fail_all

    async def generate_for_concept(
        self, concept_id, name, description, chunks, target, max_attempts, metrics,
        on_progress=None,
    ):
        if self.fail_all or name == "fails":
            raise LLMUnavailableError("service unavailable")
        for _ in range(2):
            await on_progress()
        return PipelineReport(active=2)


def _make_processor(monkeypatch, fail_all=False):
    repo = _CourseRepo()
    jobs = _TouchRepo()

    async def extract(llm, outline, max_concepts, metrics):
        return [_Concept("fails", "first"), _Concept("succeeds", "second")]

    monkeypatch.setattr(processor_module, "build_outline", lambda items: "outline")
    monkeypatch.setattr(processor_module, "extract_concepts", extract)
    monkeypatch.setattr(processor_module, "topological_order", lambda graph: [])
    processor = CourseProcessor(
        object(),
        _CourseEmbedder(),
        repo,
        _ConceptPipeline(fail_all),
        max_concepts=5,
        target_questions=2,
        max_attempts=2,
        link_min_similarity=0.0,
        model_name="test-model",
        jobs_repo=jobs,
    )
    return processor, repo, jobs


def test_one_failed_concept_leaves_course_ready_and_touches_per_attempt(monkeypatch):
    processor, repo, jobs = _make_processor(monkeypatch)

    summary = asyncio.run(processor.process_course("course", "job"))

    assert summary == (
        "2 concepts, 2 new verified questions; incomplete: fails"
    )
    assert repo.statuses == [
        ("processing", None),
        ("ready", summary),
    ]
    assert jobs.touched == ["job"] * 4


def test_all_failed_concepts_raise_and_mark_course_failed(monkeypatch):
    processor, repo, _ = _make_processor(monkeypatch, fail_all=True)

    with pytest.raises(RuntimeError, match="All concepts failed"):
        asyncio.run(processor.process_course("course", "job"))

    assert repo.statuses[0] == ("processing", None)
    assert repo.statuses[1][0] == "failed"


class _FakeCursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _FakeConnection:
    def __init__(self, existing=None):
        self.existing = existing
        self.queries = []

    def execute(self, query, params=None):
        self.queries.append((query, params))
        if query.startswith("select id::text"):
            return _FakeCursor(self.existing)
        if query.startswith("insert into jobs"):
            return _FakeCursor({"id": "new-job"})
        return _FakeCursor(None)


class _FakePool:
    def __init__(self, existing=None):
        self.connection_obj = _FakeConnection(existing)

    @contextmanager
    def connection(self):
        yield self.connection_obj


def test_enqueue_unique_returns_existing_queued_job_id():
    pool = _FakePool({"id": "existing-job"})

    result = JobsRepo(pool).enqueue_unique(
        "process_course", {"course_id": "course-1"}
    )

    assert result == "existing-job"
    assert not any(query.startswith("insert into jobs") for query, _ in pool.connection_obj.queries)


def test_enqueue_unique_inserts_when_no_queued_or_running_job_exists():
    pool = _FakePool()

    result = JobsRepo(pool).enqueue_unique(
        "process_course", {"course_id": "course-1"}
    )

    assert result == "new-job"
    assert any(query.startswith("insert into jobs") for query, _ in pool.connection_obj.queries)
