import asyncio
import json

import pytest

from app.ai.content.processing_metrics import ProcessingMetrics
from app.ai.content.question_pipeline import ChunkText, Draft, QuestionPipeline


class StubLLM:
    def __init__(self, answer_index):
        self._response = json.dumps({"answer_index": answer_index})

    async def generate(self, system, user, json_mode=False, **_):
        return self._response


class PipelineLLM:
    def __init__(self, draft):
        self._draft = draft
        self.solver_calls = 0
        self.json_modes = []

    async def generate(self, system, user, json_mode=False, **_):
        self.json_modes.append(json_mode)
        if system.startswith("You write ONE"):
            return json.dumps(self._draft)

        self.solver_calls += 1
        for line in user.splitlines():
            index, separator, option = line.partition(". ")
            if separator and option == "Correct response":
                return json.dumps({"answer_index": int(index)})
        return json.dumps({"answer_index": -1})


class TrackingEmbedder:
    def __init__(self):
        self.calls = []

    def embed_passages(self, texts):
        self.calls.append(texts)
        return [
            [float(row == column) for column in range(len(texts))]
            for row in range(len(texts))
        ]


class RecordingSink:
    def __init__(self):
        self.saved = []

    def active_stems(self, concept_id):
        return []

    def count_active(self, concept_id):
        return 0

    def save_question(self, concept_id, draft, status, verification, chunk_ids):
        self.saved.append((draft, status, verification, chunk_ids))
        return "question-id"


def build_pipeline(answer_index):
    return QuestionPipeline(
        StubLLM(answer_index),
        None,
        None,
        quote_min_chars=20,
        dup_similarity=0.92,
        option_max_similarity=0.97,
    )


def build_draft():
    return Draft(
        stem="Which option is correct?",
        options=["A", "B", "C", "D"],
        correct_index=1,
        difficulty=0.5,
        evidence_quote="The source supports this answer.",
    )


def build_generation_draft(**overrides):
    draft = {
        "stem": "Which response does the source establish?",
        "options": [
            "Distractor alpha",
            "Correct response",
            "Distractor gamma",
            "Distractor delta",
        ],
        "correct_index": 1,
        "difficulty": 0.5,
        "evidence_quote": "The source clearly establishes the correct response.",
    }
    return {**draft, **overrides}


def run_generation(draft, source, metrics=None):
    llm = PipelineLLM(draft)
    embedder = TrackingEmbedder()
    sink = RecordingSink()
    pipeline = QuestionPipeline(
        llm,
        embedder,
        sink,
        quote_min_chars=20,
        dup_similarity=0.92,
        option_max_similarity=0.97,
    )
    report = asyncio.run(
        pipeline.generate_for_concept(
            "concept-id",
            "Concept",
            "Description",
            [ChunkText("chunk-id", source)],
            target=1,
            max_attempts=1,
            metrics=metrics,
        )
    )
    return report, llm, embedder, sink


@pytest.mark.parametrize("answer_index", [0, 1, 3])
def test_solve_accepts_valid_integer_indices(answer_index):
    pipeline = build_pipeline(answer_index)

    result = asyncio.run(pipeline._solve("source text", build_draft()))

    assert result == answer_index


@pytest.mark.parametrize(
    "answer_index",
    [True, False, 1.0, 1.7, "1", None, [], {}, -1, 4],
)
def test_solve_rejects_non_integer_or_out_of_range_indices(answer_index):
    pipeline = build_pipeline(answer_index)

    result = asyncio.run(pipeline._solve("source text", build_draft()))

    assert result is None


@pytest.mark.parametrize(
    ("draft", "source", "expected_reason"),
    [
        (
            build_generation_draft(
                options=[
                    "Repeated option",
                    "Repeated option",
                    "Distractor gamma",
                    "Distractor delta",
                ]
            ),
            "The source clearly establishes the correct response.",
            "duplicate_or_empty_options",
        ),
    ],
)
def test_deterministically_rejected_candidates_skip_solver_and_embeddings(
    draft, source, expected_reason
):
    report, llm, embedder, sink = run_generation(draft, source)

    assert llm.solver_calls == 0
    assert embedder.calls == []
    assert report.rejected == 1
    assert report.reasons[expected_reason] == 1
    assert len(sink.saved) == 1
    _, status, verification, chunk_ids = sink.saved[0]
    assert status == "rejected"
    assert expected_reason in verification["reasons"]
    assert chunk_ids == ["chunk-id"]


def test_quote_that_is_not_verbatim_in_the_source_is_no_longer_a_rejection():
    """Small models paraphrase the quote. Grounding is proven by the solver (it sees only the
    source), so a paraphrased quote must not throw away an otherwise valid question."""
    report, llm, _, sink = run_generation(
        build_generation_draft(evidence_quote="This evidence is absent from the source."),
        "The source clearly establishes the correct response.",
    )
    assert report.active == 1 and report.rejected == 0
    assert llm.solver_calls == 1
    assert sink.saved[0][1] == "active"


def test_generation_and_solver_calls_are_schema_constrained():
    _, llm, _, _ = run_generation(
        build_generation_draft(), "The source clearly establishes the correct response."
    )
    assert llm.json_modes and all(isinstance(m, dict) for m in llm.json_modes)


def test_schema_rejected_candidates_skip_solver_and_embeddings():
    draft = build_generation_draft(options=["Only one", "Only two", "Only three"])

    report, llm, embedder, sink = run_generation(
        draft, "The source clearly establishes the correct response."
    )

    assert llm.solver_calls == 0
    assert embedder.calls == []
    assert report.reasons["unparseable"] == 1
    assert sink.saved == []


def test_deterministically_valid_candidate_runs_remaining_checks():
    report, llm, embedder, sink = run_generation(
        build_generation_draft(),
        "The source clearly establishes the correct response.",
    )

    assert llm.solver_calls == 1
    assert len(embedder.calls) == 1
    assert len(embedder.calls[0]) == 5
    assert report.active == 1
    assert report.rejected == 0
    assert len(sink.saved) == 1
    _, status, verification, _ = sink.saved[0]
    assert status == "active"
    assert verification["checks"].pop("grounded") is True  # = solver agreed (stored on the row)
    assert verification["checks"] == {
        "shape": True,
        "solver_agrees": True,
        "options_distinct": True,
        "not_duplicate": True,
    }


def test_target_met_skips_existing_stem_embedding():
    class CompletedSink(RecordingSink):
        def active_stems(self, concept_id):
            raise AssertionError("existing stems should not be loaded")

        def count_active(self, concept_id):
            return 1

    embedder = TrackingEmbedder()
    llm = PipelineLLM(build_generation_draft())
    pipeline = QuestionPipeline(
        llm,
        embedder,
        CompletedSink(),
        quote_min_chars=20,
        dup_similarity=0.92,
        option_max_similarity=0.97,
    )

    report = asyncio.run(
        pipeline.generate_for_concept(
            "concept-id",
            "Concept",
            "Description",
            [ChunkText("chunk-id", "The source clearly establishes the correct response.")],
            target=1,
            max_attempts=1,
        )
    )

    assert report.active == 0
    assert llm.solver_calls == 0
    assert embedder.calls == []


def test_processing_metrics_capture_calls_embeddings_and_acceptance():
    metrics = ProcessingMetrics("job-id", "course-id", "test-model")

    report, llm, embedder, _ = run_generation(
        build_generation_draft(),
        "The source clearly establishes the correct response.",
        metrics,
    )

    assert report.active == 1
    assert llm.solver_calls == 1
    assert metrics.llm_call_count == 2
    assert metrics.successful_llm_calls == 2
    assert metrics.llm_response_duration_ms >= 0
    assert metrics.llm_generation_call_duration_ms > 0
    assert metrics.solver_duration_ms > 0
    assert metrics.llm_generation_call_duration_ms + metrics.solver_duration_ms == pytest.approx(
        metrics.llm_response_duration_ms
    )
    assert metrics.embedding_duration_ms >= 0
    assert metrics.accepted_count == 1
    assert metrics.rejected_count == 0
    assert len(embedder.calls) == 1


def test_processing_metrics_capture_candidate_rejection_reason():
    metrics = ProcessingMetrics("job-id", "course-id", "test-model")
    draft = build_generation_draft(
        options=["Repeated option", "Repeated option", "Distractor gamma", "Distractor delta"]
    )

    report, _, _, _ = run_generation(
        draft,
        "The source clearly establishes the correct response.",
        metrics,
    )

    assert report.rejected == 1
    assert metrics.accepted_count == 0
    assert metrics.rejected_count == 1
    assert metrics.rejection_reasons["duplicate_or_empty_options"] == 1
