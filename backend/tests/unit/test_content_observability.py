import asyncio
import json
import logging

import httpx
import pytest

from app.ai.content.processing_metrics import ProcessingMetrics
from app.ai.content.question_pipeline import ChunkText, QuestionPipeline
from app.ai.content.validators import evaluate_candidate
from app.ai.llm.ollama_provider import OllamaProvider


def _logged_events(caplog, event_name):
    events = []
    for record in caplog.records:
        message = record.getMessage()
        if message.startswith("[") and "] " in message:
            data = json.loads(message.split("] ", 1)[1])
            if data.get("event") == event_name:
                events.append(data)
    return events


def test_evaluate_candidate_reports_maximum_similarity_scores():
    verdict = evaluate_candidate(
        stem="Which value is correct?",
        options=["Red", "Blue", "Green", "Yellow"],
        correct_index=0,
        evidence_quote="The source sentence supports this answer.",
        source_text="The source sentence supports this answer.",
        solver_index=0,
        stem_vec=[1.0, 0.0],
        option_vecs=[
            [1.0, 0.0],
            [0.8, 0.6],
            [0.0, 1.0],
            [-1.0, 0.0],
        ],
        existing_stem_vecs=[[0.8, 0.6]],
        quote_min_chars=5,
        dup_similarity=0.9,
        option_max_similarity=0.9,
    )

    assert verdict.ok
    assert verdict.checks == {
        "shape": True,
        "grounded": True,
        "solver_agrees": True,
        "options_distinct": True,
        "not_duplicate": True,
    }
    assert verdict.reasons == []
    assert verdict.scores == pytest.approx(
        {"max_duplicate_similarity": 0.8, "max_option_similarity": 0.8}
    )


def test_empty_similarity_comparisons_report_zero():
    verdict = evaluate_candidate(
        stem="Which value is correct?",
        options=["Red", "Blue", "Green", "Yellow"],
        correct_index=0,
        evidence_quote="The source sentence supports this answer.",
        source_text="The source sentence supports this answer.",
        solver_index=0,
        stem_vec=[1.0, 0.0],
        option_vecs=[],
        existing_stem_vecs=[],
        quote_min_chars=5,
        dup_similarity=0.9,
        option_max_similarity=0.9,
    )

    assert verdict.scores == {
        "max_duplicate_similarity": 0.0,
        "max_option_similarity": 0.0,
    }


def test_concept_summary_and_chunk_count(caplog):
    caplog.set_level(logging.INFO, logger="processing")
    metrics = ProcessingMetrics("job-1", "course-1", "model-1")

    metrics.concept_started("concept-1", 3)
    metrics.llm_call_count = 2
    metrics.record_candidate(True, [], 1, {"max_duplicate_similarity": 0.2})
    metrics.record_candidate(False, ["grounded"], 2, {"max_option_similarity": 0.8})
    metrics.concept_finished()

    started = _logged_events(caplog, "concept_started")[0]
    summary = _logged_events(caplog, "concept_finished")[0]
    assert started["chunk_count"] == 3
    assert summary["concept_id"] == "concept-1"
    assert summary["llm_calls"] == 2
    assert summary["accepted"] == 1
    assert summary["rejected"] == 1
    assert summary["seconds"] >= 0
    assert summary["seconds_per_accepted"] == summary["seconds"]
    assert summary["llm_calls_per_accepted"] == 2


def test_llm_stats_are_logged_and_aggregated(caplog):
    caplog.set_level(logging.INFO, logger="processing")
    metrics = ProcessingMetrics("job-1", "course-1", "model-1")
    stats = {
        "total_duration": 1_000_000_000,
        "load_duration": 100_000_000,
        "prompt_eval_count": 40,
        "eval_count": 20,
        "eval_duration": 400_000_000,
    }

    response = asyncio.run(
        metrics.call_llm("generation", 1, lambda: _async_result("answer"), lambda: stats)
    )
    metrics.finish("success")

    assert response == "answer"
    call = _logged_events(caplog, "call_completed")[0]
    finished = _logged_events(caplog, "processing_finished")[0]
    assert call["eval_count"] == 20
    assert call["tokens_per_second"] == 50.0
    assert finished["llm_eval_count"] == 20
    assert finished["llm_prompt_eval_count"] == 40
    assert finished["llm_tokens_per_second"] == 50.0


async def _async_result(value):
    return value


def test_ollama_provider_retains_chat_statistics():
    stats = {
        "total_duration": 9,
        "load_duration": 2,
        "prompt_eval_count": 3,
        "eval_count": 4,
        "eval_duration": 5,
    }

    async def run():
        provider = OllamaProvider("http://ollama.test", "model", 1.0)
        await provider._client.aclose()
        provider._client = httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(
                    200,
                    json={"message": {"content": "answer"}, **stats},
                )
            )
        )
        try:
            assert await provider.generate("system", "user") == "answer"
            assert provider.last_stats == stats
        finally:
            await provider.aclose()

    asyncio.run(run())


class _PipelineLLM:
    async def generate(self, system, user, json_mode=False, **_):
        if "You write ONE multiple-choice question" in system:
            return json.dumps(
                {
                    "stem": "Which value is correct?",
                    "options": ["Red", "Blue", "Green", "Yellow"],
                    "correct_index": 0,
                    "difficulty": 0.5,
                    "evidence_quote": "The source sentence supports this answer.",
                    "explanation": "The evidence states the answer.",
                }
            )
        return json.dumps({"answer_index": 0})


class _PipelineEmbedder:
    def embed_passages(self, texts):
        return [
            [1.0 if i == j else 0.0 for j in range(len(texts))]
            for i in range(len(texts))
        ]


class _PipelineSink:
    def __init__(self):
        self.saved = None

    def active_stems(self, concept_id):
        return []

    def count_active(self, concept_id):
        return 0

    def save_question(self, concept_id, draft, status, verification, chunk_ids):
        self.saved = verification
        return "question-1"


def test_question_pipeline_persists_and_logs_verdict_scores(caplog):
    caplog.set_level(logging.INFO, logger="processing")
    sink = _PipelineSink()
    metrics = ProcessingMetrics("job-1", "course-1", "model-1")
    pipeline = QuestionPipeline(
        _PipelineLLM(),
        _PipelineEmbedder(),
        sink,
        quote_min_chars=5,
        dup_similarity=0.9,
        option_max_similarity=0.9,
    )

    asyncio.run(
        pipeline.generate_for_concept(
            "concept-1",
            "Concept",
            "Description",
            [ChunkText("chunk-1", "The source sentence supports this answer.")],
            target=1,
            max_attempts=1,
            metrics=metrics,
        )
    )

    assert set(sink.saved["scores"]) == {
        "max_duplicate_similarity",
        "max_option_similarity",
    }
    assert _logged_events(caplog, "candidate_accepted") or _logged_events(
        caplog, "candidate_rejected"
    )
    candidate_events = (
        _logged_events(caplog, "candidate_accepted")
        + _logged_events(caplog, "candidate_rejected")
    )
    assert set(candidate_events[0]["scores"]) == set(sink.saved["scores"])


