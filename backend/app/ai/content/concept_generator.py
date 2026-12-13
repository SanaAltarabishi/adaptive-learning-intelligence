"""Generates the verified questions of ONE concept (one stage), with a hard time budget.

This replaces the old "generate for the whole course in a single 15-minute job" design:
a job is small, independent, retryable, and the student only ever waits for the stage
they are about to open."""
import asyncio
import logging
import time

from app.ai.content.question_pipeline import ChunkText, QuestionPipeline
from app.core.config import get_settings

log = logging.getLogger("concept_generator")


class ConceptGenerator:
    def __init__(self, pipeline: QuestionPipeline, content_repo, jobs_repo=None, *,
                 target: int | None = None, max_attempts: int | None = None,
                 time_budget_seconds: int | None = None, min_ready: int | None = None) -> None:
        s = get_settings()
        self._pipe, self._repo, self._jobs = pipeline, content_repo, jobs_repo
        self._target = s.stage_target_questions if target is None else target
        self._max_attempts = s.stage_max_attempts if max_attempts is None else max_attempts
        self._budget = s.stage_time_budget_seconds if time_budget_seconds is None else time_budget_seconds
        self._min_ready = s.min_questions_per_stage if min_ready is None else min_ready

    async def generate(self, concept_id: str, job_id: str | None = None) -> str:
        info = await asyncio.to_thread(self._repo.concept_course_and_name, concept_id)
        if info is None:
            return "concept no longer exists"
        await asyncio.to_thread(self._repo.set_concept_status, concept_id, "generating", None)
        started = time.monotonic()
        last_touch = 0.0

        async def on_progress() -> bool:
            nonlocal last_touch
            now = time.monotonic()
            if self._jobs is not None and job_id and now - last_touch >= 20:
                last_touch = now
                await asyncio.to_thread(self._jobs.touch, job_id)
            return now - started >= self._budget  # True -> pipeline stops

        try:
            texts = await asyncio.to_thread(self._repo.concept_chunks, concept_id)
            chunks = [ChunkText(i, t) for i, t in texts]
            report = await self._pipe.generate_for_concept(
                concept_id, info["name"], info["description"] or "", chunks,
                self._target, self._max_attempts, None, on_progress=on_progress)
            have = await asyncio.to_thread(self._repo.count_active, concept_id)
        except Exception as exc:  # noqa: BLE001 - recorded on the concept, then the job retries
            await asyncio.to_thread(self._repo.set_concept_status, concept_id, "failed",
                                    f"{type(exc).__name__}: {exc}"[:300])
            raise
        if have >= self._min_ready:
            await asyncio.to_thread(self._repo.set_concept_status, concept_id, "ready", None)
            return f"{info['name']}: {have} questions"
        reason = report.exhaustion_reason or report.stop_reason or "not_enough_valid_questions"
        await asyncio.to_thread(self._repo.set_concept_status, concept_id, "failed",
                                f"only {have} verified questions ({reason})")
        return f"{info['name']}: failed ({have} questions, {reason})"
