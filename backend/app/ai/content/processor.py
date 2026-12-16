import asyncio
import time

from app.learning.placement import MIN_STAGES_FOR_PLACEMENT
from app.learning.placement_prep import prepare_placement
from app.ai.content.concept_extractor import build_outline, extract_concepts
from app.ai.content.concept_linker import assign_chunks
from app.ai.content.processing_metrics import ProcessingMetrics
from app.core.config import get_settings
from app.learning.graph import CycleDetected, topological_order
from app.learning.stages import stable_order
from app.repositories.jobs_repo import PRIORITY_QUESTIONS


class CourseProcessor:
    """Runs after upload: concepts -> prerequisites -> chunk linking -> queue stage 1."""

    def __init__(
        self,
        llm,
        embedder,
        content_repo,
        pipeline=None,
        *,
        max_concepts: int,
        target_questions: int = 8,
        max_attempts: int = 24,
        link_min_similarity: float = 0.0,
        model_name: str = "",
        jobs_repo=None,
        **_: object,
    ) -> None:
        self._llm, self._emb, self._repo, self._pipe = (
            llm,
            embedder,
            content_repo,
            pipeline,
        )
        self._jobs_repo = jobs_repo
        self._max_concepts = max_concepts
        self._target = target_questions
        self._max_attempts = max_attempts
        self._link_min = link_min_similarity
        self._model_name = model_name
        self._max_questions_per_fact = max(1, get_settings().max_questions_per_fact)

    def _effective_target(self, fact_count: int) -> int:
        return min(self._target, fact_count * self._max_questions_per_fact)

    async def process_course(
        self, course_id: str, job_id: str, force: bool = False
    ) -> str:
        repo = self._repo
        metrics = ProcessingMetrics(job_id, course_id, self._model_name)
        metrics.emit("COURSE", "processing_started")
        metrics.emit("LLM", "model_configured", model_status="not_verified")
        await asyncio.to_thread(repo.set_course_status, course_id, "processing", None)
        status = "failed"
        try:
            summary = await self._run(course_id, metrics, job_id, force)
        except Exception as exc:
            metrics.emit("COURSE", "processing_failed", error_type=type(exc).__name__)
            await asyncio.to_thread(
                repo.set_course_status, course_id, "failed", str(exc)[:500]
            )
            raise
        else:
            outcome = await self._settle(course_id, summary)
            status = "failed" if outcome == "failed" else "completed"
            return summary
        finally:
            metrics.finish(status)

    async def _settle(self, course_id: str, summary: str) -> str:
        """`ready` only when the level test is complete (the repo decides). Without a job queue
        (no generation at all) the course is simply ready."""
        finalize = getattr(self._repo, "finalize_course_readiness", None)
        if self._jobs_repo is None or finalize is None:
            await asyncio.to_thread(self._repo.set_course_status, course_id, "ready", summary)
            return "ready"
        return await asyncio.to_thread(finalize, course_id, summary)

    async def _prepare_placement(self, course_id: str) -> None:
        """Select the test concepts and queue their question generation (idempotent)."""
        if self._jobs_repo is None:
            return
        order = await asyncio.to_thread(self._repo.concept_order, course_id)
        prereqs = await asyncio.to_thread(self._repo.prerequisites, course_id)
        await asyncio.to_thread(
            prepare_placement, self._repo, self._jobs_repo, course_id,
            stable_order(order, prereqs),
        )

    async def _finish_roadmap(self, course_id: str, drafts, ids: dict[str, str]) -> str:
        if self._jobs_repo is not None:
            roots = [ids[d.name] for d in drafts if not d.prerequisites][:1] or [
                ids[drafts[0].name]
            ]
            if len(drafts) < MIN_STAGES_FOR_PLACEMENT:
                # No level test is offered for so few stages: start the first stage right away.
                # Otherwise it waits for the test, so its questions can follow the level.
                for cid in roots:
                    await asyncio.to_thread(self._repo.set_concept_status, cid, "queued", None)
                    await asyncio.to_thread(
                        self._jobs_repo.enqueue_concept, cid, PRIORITY_QUESTIONS
                    )

            if len(drafts) >= MIN_STAGES_FOR_PLACEMENT:
                await self._prepare_placement(course_id)
        return f"{len(drafts)} concepts (questions are generated stage by stage)"

    async def _run(
        self,
        course_id: str,
        metrics: ProcessingMetrics,
        job_id: str | None = None,
        force: bool = False,
    ) -> str:
        repo = self._repo
        last_job_touch: float | None = None

        async def touch_job_if_due() -> None:
            nonlocal last_job_touch
            if self._jobs_repo is None or job_id is None:
                return
            now = time.monotonic()
            if last_job_touch is None or now - last_job_touch >= 30:
                await asyncio.to_thread(self._jobs_repo.touch, job_id)
                last_job_touch = time.monotonic()

        if force:
            await asyncio.to_thread(repo.delete_course_concepts, course_id)
        if not force and self._jobs_repo is not None:
            existing = await asyncio.to_thread(repo.prerequisites, course_id)
            if existing:
                await self._prepare_placement(course_id)  # a retry resumes the level test
                return f"{len(existing)} concepts (roadmap kept)"
        items = await asyncio.to_thread(repo.course_outline_items, course_id)
        if not items:
            raise ValueError("Course has no content to process")
        metrics.emit("CONCEPT", "extraction_started")
        started = time.perf_counter()
        concept_cap = max(3, min(self._max_concepts, len(items)))
        try:
            drafts = await extract_concepts(
                self._llm, build_outline(items), concept_cap, metrics
            )
        except Exception as exc:
            duration_ms = (time.perf_counter() - started) * 1000
            metrics.add_stage_duration("concept_extraction", duration_ms)
            metrics.emit(
                "CONCEPT",
                "extraction_failed",
                duration_ms=round(duration_ms, 1),
                error_type=type(exc).__name__,
            )
            raise
        duration_ms = (time.perf_counter() - started) * 1000
        metrics.add_stage_duration("concept_extraction", duration_ms)
        metrics.emit(
            "CONCEPT",
            "extraction_completed",
            duration_ms=round(duration_ms, 1),
            concept_count=len(drafts),
        )
        await touch_job_if_due()
        if not drafts:
            raise ValueError("Could not extract concepts from the material")

        save = getattr(repo, "save_roadmap", None)
        if save is not None:  # one transaction instead of a round trip per concept and edge
            ids = await asyncio.to_thread(save, course_id, drafts)
        else:
            ids = {}
            for i, d in enumerate(drafts):
                ids[d.name] = await asyncio.to_thread(
                    repo.upsert_concept, course_id, d.name, d.description, i
                )
            for d in drafts:
                for p in d.prerequisites:
                    await asyncio.to_thread(repo.add_prerequisite, ids[d.name], ids[p])
        try:
            topological_order(await asyncio.to_thread(repo.prerequisites, course_id))
        except CycleDetected as exc:
            raise ValueError(str(exc)) from exc

        concept_texts = [f"{d.name}. {d.description}" for d in drafts]
        cvecs = await metrics.embed(self._emb, concept_texts, "concept_vectors")
        chunk_vecs = await asyncio.to_thread(repo.chunk_embeddings, course_id)
        mapping = assign_chunks(
            chunk_vecs, {ids[d.name]: v for d, v in zip(drafts, cvecs)}, self._link_min,
            min_chunks=get_settings().concept_min_chunks,
        )
        await asyncio.to_thread(repo.assign_chunk_concepts, mapping)

        return await self._finish_roadmap(course_id, drafts, ids)
