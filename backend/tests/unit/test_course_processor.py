import asyncio
import json

from app.ai.content.course_builder import CourseProcessor
from app.ai.content.question_pipeline import PipelineReport


class StubLLM:
    async def generate(self, system, user, json_mode=False, **_):
        return json.dumps(
            {
                "concepts": [
                    {"name": "Basics", "description": "Core ideas", "prerequisites": []}
                ]
            }
        )


class StubEmbedder:
    def embed_passages(self, texts):
        return [[1.0, 0.0] for _ in texts]


class StubContentRepo:
    def __init__(self):
        self.statuses = []

    def set_course_status(self, course_id, status, detail):
        self.statuses.append(status)

    def course_outline_items(self, course_id):
        return [(["Chapter"], "Private source passage.")]

    def upsert_concept(self, course_id, name, description, order):
        return "concept-id"

    def add_prerequisite(self, concept_id, prerequisite_id):
        pass

    def prerequisites(self, course_id):
        return {"concept-id": []}

    def chunk_embeddings(self, course_id):
        return {"chunk-id": [1.0, 0.0]}

    def assign_chunk_concepts(self, mapping):
        pass

    def set_concept_status(self, concept_id, status, error=None):
        pass

    def concept_chunks(self, concept_id):
        return [("chunk-id", "Private source passage.")]


class StubQuestionPipeline:
    async def generate_for_concept(
        self, concept_id, name, description, chunks, target, max_attempts, metrics
    ):
        metrics.record_candidate(True, [], 1)
        return PipelineReport(active=1)


def test_course_processor_logs_job_metrics_without_source_text(caplog):
    """Roadmap only: questions are generated later, per concept, by ConceptGenerator."""
    repo = StubContentRepo()
    processor = CourseProcessor(
        StubLLM(),
        StubEmbedder(),
        repo,
        StubQuestionPipeline(),
        max_concepts=5,
        target_questions=1,
        max_attempts=1,
        link_min_similarity=0.0,
        model_name="test-model",
    )
    caplog.set_level("INFO", logger="processing")

    asyncio.run(processor.process_course("course-id", "job-id"))

    log_text = caplog.text
    assert '"event": "processing_started"' in log_text
    assert '"event": "extraction_completed"' in log_text
    assert '"event": "processing_finished"' in log_text
    assert '"job_id": "job-id"' in log_text
    assert '"course_id": "course-id"' in log_text
    assert '"concept_extraction_duration_ms":' in log_text
    assert '"question_pipeline_wall_duration_ms":' in log_text
    assert '"llm_generation_call_duration_ms":' in log_text
    assert '"embedding_duration_ms":' in log_text
    assert '"llm_call_count": 1' in log_text
    assert '"llm_average_response_duration_ms":' in log_text
    assert "Basics" not in log_text
    assert "Private source passage." not in log_text
    assert repo.statuses == ["processing", "ready"]
