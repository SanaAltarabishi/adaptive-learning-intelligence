import asyncio
import json
from collections import Counter

from app.ai.content import processor as processor_module
from app.ai.content.processor import CourseProcessor
from app.ai.content.question_pipeline import (
    ChunkText,
    PipelineReport,
    QuestionPipeline,
    build_source,
)
from app.ai.content.validators import evaluate_candidate

_DRAFT = {
    "stem": "Which value is correct?",
    "options": ["Red", "Blue", "Green", "Yellow"],
    "correct_index": 0,
    "difficulty": 0.5,
    "evidence_quote": "The source sentence supports this answer.",
    "explanation": "The source supports the correct value.",
}
_SOURCE = "The source sentence supports this answer."


class _LLM:
    def __init__(self, solver_index=0):
        self.solver_index = solver_index
        self.solver_calls = 0
        self.prompts = []

    async def generate(self, system, user, json_mode=False):
        if system.startswith("You write ONE"):
            self.prompts.append(user)
            return json.dumps(_DRAFT)
        self.solver_calls += 1
        return json.dumps({"answer_index": self.solver_index})


class _Embedder:
    def __init__(self, duplicate=False, options_duplicate=False):
        self.duplicate = duplicate
        self.options_duplicate = options_duplicate
        self.calls = []

    def embed_passages(self, texts):
        self.calls.append(texts)
        if len(texts) == 1:
            return [[1.0, 0.0, 0.0, 0.0, 0.0]]
        if self.duplicate:
            return [
                [1.0, 0.0, 0.0, 0.0, 0.0],
                [0.0, 1.0, 0.0, 0.0, 0.0],
                [0.0, 0.0, 1.0, 0.0, 0.0],
                [0.0, 0.0, 0.0, 1.0, 0.0],
                [0.0, 0.0, 0.0, 0.0, 1.0],
            ]
        if self.options_duplicate:
            return [[1.0, 0.0, 0.0, 0.0, 0.0]] + [
                [0.0, 1.0, 0.0, 0.0, 0.0] for _ in texts[1:]
            ]
        return [
            [1.0, 0.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 0.0, 1.0],
        ]


class _Sink:
    def __init__(self, stems=None, active=0):
        self.stems = stems or []
        self.active = active
        self.saved = []

    def active_stems(self, concept_id):
        return self.stems

    def count_active(self, concept_id):
        return self.active

    def save_question(self, concept_id, draft, status, verification, chunk_ids):
        self.saved.append((draft, status, verification, chunk_ids))
        if status == "active":
            self.active += 1
        return f"q-{len(self.saved)}"


def _pipeline(llm, embedder, sink, failure_cap=4):
    return QuestionPipeline(
        llm,
        embedder,
        sink,
        quote_min_chars=5,
        dup_similarity=0.9,
        option_max_similarity=0.9,
        consecutive_failure_cap=failure_cap,
    )


def test_reordered_verdict_matches_evaluate_candidate_for_nonduplicate():
    llm = _LLM(solver_index=0)
    embedder = _Embedder()
    sink = _Sink()
    pipeline = _pipeline(llm, embedder, sink)

    asyncio.run(
        pipeline.generate_for_concept(
            "concept",
            "Concept",
            "Description",
            [ChunkText("chunk", _SOURCE)],
            target=1,
            max_attempts=1,
        )
    )

    draft, status, verification, _ = sink.saved[0]
    vectors = embedder.embed_passages([draft["stem"]] + draft["options"])
    expected = evaluate_candidate(
        stem=draft["stem"],
        options=draft["options"],
        correct_index=draft["correct_index"],
        evidence_quote=draft["evidence_quote"],
        source_text=_SOURCE,
        solver_index=0,
        stem_vec=vectors[0],
        option_vecs=vectors[1:],
        existing_stem_vecs=[],
        quote_min_chars=5,
        dup_similarity=0.9,
        option_max_similarity=0.9,
    )

    assert status == ("active" if expected.ok else "rejected")
    assert verification["checks"] == expected.checks
    assert verification["reasons"] == expected.reasons
    assert verification["scores"] == expected.scores


def test_duplicate_embedding_rejects_without_calling_solver_and_prompt_avoids_stems():
    old_stem = "Previously active question " + ("x" * 250)
    llm = _LLM()
    embedder = _Embedder(duplicate=True)
    sink = _Sink(stems=[old_stem], active=1)
    pipeline = _pipeline(llm, embedder, sink)

    asyncio.run(
        pipeline.generate_for_concept(
            "concept",
            "Concept",
            "Description",
            [ChunkText("chunk", _SOURCE)],
            target=2,
            max_attempts=1,
        )
    )

    _, status, verification, _ = sink.saved[0]
    assert status == "rejected"
    assert verification["reasons"] == ["not_duplicate"]
    assert llm.solver_calls == 0
    assert llm.prompts[0].startswith("Do not repeat or rephrase these questions:")
    avoid_line = llm.prompts[0].splitlines()[1]
    assert len(avoid_line.removeprefix("- ")) == 200


def test_build_source_prefers_unused_evidence_chunks():
    chunks = [
        ChunkText("a", "chunk A"),
        ChunkText("b", "chunk B"),
        ChunkText("c", "chunk C"),
    ]

    _, ids = build_source(chunks, 0, used_chunk_ids={"a"})

    assert ids == ["b", "c"]


def test_same_reason_streak_changes_window_and_difficulty_then_stops():
    llm = _LLM()
    embedder = _Embedder(options_duplicate=True)
    sink = _Sink()
    pipeline = _pipeline(llm, embedder, sink, failure_cap=2)

    report = asyncio.run(
        pipeline.generate_for_concept(
            "concept",
            "Concept",
            "Description",
            [ChunkText("a", _SOURCE), ChunkText("b", "Another source chunk.")],
            target=1,
            max_attempts=10,
        )
    )

    assert report.attempts == 4
    assert report.stop_reason == "consecutive_failure_cap"
    assert llm.solver_calls == 0
    assert llm.prompts[1] != llm.prompts[2]
    assert llm.prompts[1].split("Target difficulty: ", 1)[1].splitlines()[0] != (
        llm.prompts[2].split("Target difficulty: ", 1)[1].splitlines()[0]
    )


class _ConceptRepo:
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
        return [("chunk", f"source for {concept_id}")]


class _ConceptEmbedder:
    def embed_passages(self, texts):
        return [[float(index + 1), 0.0] for index, _ in enumerate(texts)]


class _FairPipeline:
    def __init__(self):
        self.calls = []
        self.accepted = Counter()

    async def generate_for_concept(
        self, concept_id, name, description, chunks, target, max_attempts, metrics,
        on_progress=None,
    ):
        self.calls.append(name)
        if name == "hard":
            return PipelineReport(
                active=0,
                rejected=max_attempts,
                reasons=Counter({"grounded": max_attempts}),
                attempts=max_attempts,
            )
        accepted = max(0, target - self.accepted[name])
        self.accepted[name] += accepted
        return PipelineReport(active=accepted, attempts=1, target_met=True)


def test_round_scheduling_gives_other_concepts_a_turn(monkeypatch):
    async def extract(llm, outline, max_concepts, metrics):
        return [
            SimpleConcept("hard", "hard concept"),
            SimpleConcept("easy", "easy concept"),
        ]

    monkeypatch.setattr(processor_module, "build_outline", lambda items: "outline")
    monkeypatch.setattr(processor_module, "extract_concepts", extract)
    monkeypatch.setattr(processor_module, "topological_order", lambda graph: [])
    pipe = _FairPipeline()
    repo = _ConceptRepo()
    processor = CourseProcessor(
        object(),
        _ConceptEmbedder(),
        repo,
        pipe,
        max_concepts=5,
        target_questions=2,
        max_attempts=4,
        link_min_similarity=0,
        model_name="test",
        min_questions_per_stage=1,
        round_attempts=2,
        concept_time_budget_seconds=60,
    )

    summary = asyncio.run(processor.process_course("course", "job"))

    assert pipe.calls[:2] == ["hard", "easy"]
    assert summary == "2 concepts, 1 new verified questions"
    assert repo.statuses[-1] == ("ready", summary)


class SimpleConcept:
    def __init__(self, name, description):
        self.name = name
        self.description = description
        self.prerequisites = []
