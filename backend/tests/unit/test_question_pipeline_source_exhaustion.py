import asyncio
import json
from types import SimpleNamespace

from app.ai.content.course_builder import CourseProcessor
from app.ai.content.processing_metrics import ProcessingMetrics
from app.ai.content.question_pipeline import (
    ChunkText,
    QuestionPipeline,
    is_fact_covered,
    split_facts,
)


class FakeLLM:
    def __init__(self, response: str):
        self.response = response
        self.prompts: list[str] = []

    async def generate(self, system: str, prompt: str, *, json_mode: bool = False, **_) -> str:
        self.prompts.append(prompt)
        return self.response


class FakeEmbedder:
    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


class FakeSink:
    def __init__(self, evidence: list[str] | None = None):
        self.evidence = evidence or []

    def count_active(self, concept_id: str) -> int:
        return 0

    def active_stems(self, concept_id: str) -> list[str]:
        return ["An existing question about evaporation"]

    def active_evidence(self, concept_id: str) -> list[str]:
        return self.evidence

    def save_question(self, *args, **kwargs) -> str:
        return "question-id"


def use_test_settings(monkeypatch, *, exhaustion_streak: int = 4) -> None:
    monkeypatch.setattr(
        "app.ai.content.question_pipeline.get_settings",
        lambda: SimpleNamespace(
            consecutive_failure_cap=100,
            exhaustion_streak=exhaustion_streak,
            max_questions_per_fact=1,
        ),
    )


def test_duplicate_exhaustion_stops_after_configured_streak(monkeypatch) -> None:
    use_test_settings(monkeypatch, exhaustion_streak=3)
    llm = FakeLLM(
        json.dumps(
            {
                "stem": "How does evaporation happen?",
                "options": ["A", "B", "C", "D"],
                "correct_index": 0,
                "difficulty": 0.5,
                "evidence_quote": "Water changes into vapor when heated.",
                "explanation": "The source states this directly.",
            }
        )
    )
    pipeline = QuestionPipeline(
        llm, FakeEmbedder(), FakeSink(),
        quote_min_chars=10, dup_similarity=0.9, option_max_similarity=0.97,
    )

    report = asyncio.run(
        pipeline.generate_for_concept(
            "concept-1",
            "Evaporation",
            "Water changing into vapor",
            [ChunkText("chunk-1", "Water changes into vapor when heated.")],
            target=8,
            max_attempts=10,
        )
    )

    assert report.attempts == 1
    assert report.stop_reason == "concept_exhausted"
    assert report.exhaustion_reason == "no_uncovered_facts"
    assert report.reasons["not_duplicate"] == 1
    assert "Do not ask about the same fact, even rephrased" in llm.prompts[0]
    assert len(llm.prompts) == 1


def test_effective_target_scales_with_fact_count(monkeypatch) -> None:
    monkeypatch.setattr(
        "app.ai.content.course_builder.get_settings",
        lambda: SimpleNamespace(max_questions_per_fact=2, quote_min_chars=10),
    )
    processor = CourseProcessor(
        None,
        None,
        None,
        None,
        max_concepts=1,
        target_questions=8,
        max_attempts=10,
        link_min_similarity=0.0,
        model_name="test",
        min_questions_per_stage=4,
        round_attempts=2,
        concept_time_budget_seconds=60,
        course_time_budget_seconds=0,
    )

    assert processor._effective_target(0) == 0
    assert processor._effective_target(2) == 4
    assert processor._effective_target(4) == 8
    assert processor._effective_target(12) == 8


def test_question_angles_rotate_per_attempt(monkeypatch) -> None:
    use_test_settings(monkeypatch, exhaustion_streak=20)
    llm = FakeLLM("not valid json")
    pipeline = QuestionPipeline(
        llm, FakeEmbedder(), FakeSink(),
        quote_min_chars=10, dup_similarity=0.9, option_max_similarity=0.97,
    )

    asyncio.run(
        pipeline.generate_for_concept(
            "concept-1",
            "Evaporation",
            "Water changing into vapor",
            [ChunkText("chunk-1", "Water changes into vapor when heated.")],
            target=8,
            max_attempts=7,
        )
    )

    assert [
        prompt.split("Question angle: ", 1)[1].splitlines()[0]
        for prompt in llm.prompts
    ] == [
        "definition",
        "cause/effect",
        "comparison",
        "example/application",
        "which is NOT",
        "true/false-style statement choice",
        "sequence/ordering",
    ]


def test_source_facts_include_sentences_rows_and_short_code_blocks() -> None:
    facts = split_facts(
        [
            ChunkText(
                "chunk-1",
                "Solar energy warms the surface. Warm air rises into the atmosphere.\n"
                "| Process | Result |\n| --- | --- |\n"
                "| Condensation | Clouds form from cooled vapor |\n"
                "```python\n"
                "temperature = 20\n"
                "print(temperature)\n"
                "```",
            )
        ],
        min_chars=20,
    )

    texts = [fact.text for fact in facts]
    assert "Solar energy warms the surface." in texts
    assert "Warm air rises into the atmosphere." in texts
    assert "| Process | Result |" in texts
    assert "| Condensation | Clouds form from cooled vapor |" in texts
    assert "```python\ntemperature = 20\nprint(temperature)\n```" in texts
    assert "| --- | --- |" not in texts


def test_evidence_quotes_cover_normalized_facts() -> None:
    assert is_fact_covered(
        "Water changes into vapor when heated.",
        ["The source says water changes into vapor when heated."],
    )
    assert is_fact_covered(
        "Water changes into vapor when heated.",
        ["water changes into vapor"],
    )
    assert not is_fact_covered(
        "Water changes into vapor when heated.",
        ["Clouds form from cooled vapor."],
    )


def test_all_covered_facts_stop_without_generation_calls(monkeypatch) -> None:
    use_test_settings(monkeypatch)
    fact = "Water changes into vapor when heated."
    llm = FakeLLM("not valid json")
    pipeline = QuestionPipeline(
        llm,
        FakeEmbedder(),
        FakeSink(evidence=[fact]),
        quote_min_chars=10,
        dup_similarity=0.9,
        option_max_similarity=0.97,
    )
    metrics = ProcessingMetrics("job-1", "course-1", "test")

    report = asyncio.run(
        pipeline.generate_for_concept(
            "concept-1",
            "Evaporation",
            "Water changing into vapor",
            [ChunkText("chunk-1", fact)],
            target=8,
            max_attempts=7,
            metrics=metrics,
        )
    )

    assert llm.prompts == []
    assert report.attempts == 0
    assert report.stop_reason == "concept_exhausted"
    assert report.exhaustion_reason == "no_uncovered_facts"
    assert metrics.db_duration_ms == report.db_duration_ms
