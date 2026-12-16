import asyncio
import time

from app.ai.content.concept_extractor import build_outline, extract_concepts
from app.ai.content.concept_linker import assign_chunks
from app.ai.content.processing_metrics import ProcessingMetrics
from app.core.config import get_settings
from app.learning.graph import CycleDetected, topological_order
from app.learning.stages import stable_order
from app.repositories.jobs_repo import PRIORITY_PREFETCH, PRIORITY_QUESTIONS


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
            await asyncio.to_thread(repo.set_course_status, course_id, "ready", summary)
            status = "completed"
            return summary
        finally:
            metrics.finish(status)

    async def _finish_roadmap(self, course_id: str, drafts, ids: dict[str, str]) -> str:
        if self._jobs_repo is not None:
            roots = [ids[d.name] for d in drafts if not d.prerequisites][:1] or [
                ids[drafts[0].name]
            ]
            for cid in roots:
                await asyncio.to_thread(self._repo.set_concept_status, cid, "queued", None)
                await asyncio.to_thread(
                    self._jobs_repo.enqueue_concept, cid, PRIORITY_QUESTIONS
                )

            # Pre-warm at most the single midpoint placement probe at low priority
            settings = get_settings()
            if (
                settings.placement_prefetch
                and len(drafts) >= 4
                and callable(getattr(self._jobs_repo, "enqueue_placement_probe", None))
            ):
                prereqs = await asyncio.to_thread(self._repo.prerequisites, course_id)
                ordered_ids = stable_order([ids[d.name] for d in drafts], prereqs)
                mid_cid = ordered_ids[len(ordered_ids) // 2]
                if mid_cid not in roots:
                    await asyncio.to_thread(
                        self._repo.set_concept_status, mid_cid, "queued", None
                    )
                    await asyncio.to_thread(
                        self._jobs_repo.enqueue_placement_probe,
                        mid_cid,
                        PRIORITY_PREFETCH,
                    )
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

        ids: dict[str, str] = {}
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
            chunk_vecs, {ids[d.name]: v for d, v in zip(drafts, cvecs)}, self._link_min
        )
        await asyncio.to_thread(repo.assign_chunk_concepts, mapping)

        return await self._finish_roadmap(course_id, drafts, ids)
