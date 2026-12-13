

import asyncio
import inspect
import time
from collections import Counter

from app.ai.content.concept_extractor import build_outline, extract_concepts
from app.ai.content.concept_linker import assign_chunks
from app.ai.content.processing_metrics import ProcessingMetrics
from app.ai.content.question_pipeline import ChunkText, QuestionPipeline, split_facts
from app.core.config import get_settings
from app.learning.graph import CycleDetected, topological_order


class CourseProcessor:
    """Runs after upload: concepts -> prerequisites -> chunk linking -> verified questions."""

    def __init__(self, llm, embedder, content_repo, pipeline: QuestionPipeline, *,
                 max_concepts: int, target_questions: int, max_attempts: int,
                 link_min_similarity: float, model_name: str, jobs_repo=None,
                 min_questions_per_stage: int | None = None,
                 round_attempts: int | None = None,
                 concept_time_budget_seconds: int | None = None,
                 course_time_budget_seconds: int | None = None) -> None:
        self._llm, self._emb, self._repo, self._pipe = llm, embedder, content_repo, pipeline
        self._jobs_repo = jobs_repo
        self._max_concepts, self._target, self._max_attempts = max_concepts, target_questions, max_attempts
        self._link_min = link_min_similarity
        self._model_name = model_name
        settings = get_settings()
        self._min_questions_per_stage = (
            settings.min_questions_per_stage
            if min_questions_per_stage is None
            else min_questions_per_stage
        )
        self._quote_min_chars = settings.quote_min_chars
        self._max_questions_per_fact = max(1, settings.max_questions_per_fact)
        self._round_attempts = max(
            1, settings.round_attempts if round_attempts is None else round_attempts
        )
        self._concept_time_budget_seconds = (
            settings.concept_time_budget_seconds
            if concept_time_budget_seconds is None
            else concept_time_budget_seconds
        )
        self._course_time_budget_seconds = max(
            0,
            settings.course_time_budget_seconds
            if course_time_budget_seconds is None
            else course_time_budget_seconds,
        )

    def _effective_target(self, fact_count: int) -> int:
        return min(self._target, fact_count * self._max_questions_per_fact)

    async def process_course(self, course_id: str, job_id: str, force: bool = False) -> str:
        repo = self._repo
        metrics = ProcessingMetrics(job_id, course_id, self._model_name)
        metrics.emit("COURSE", "processing_started")
        metrics.emit("LLM", "model_configured", model_status="not_verified")
        await asyncio.to_thread(repo.set_course_status, course_id, "processing", None)
        status = "failed"
        try:
            summary = await (self._run(course_id, metrics, job_id, force) if force
                             else self._run(course_id, metrics, job_id))
        except Exception as exc:
            metrics.emit("COURSE", "processing_failed", error_type=type(exc).__name__)
            await asyncio.to_thread(repo.set_course_status, course_id, "failed", str(exc)[:500])
            raise
        else:
            await asyncio.to_thread(repo.set_course_status, course_id, "ready", summary)
            status = "completed"
            return summary
        finally:
            metrics.finish(status)

    async def _finish_roadmap(self, course_id: str, drafts, ids: dict[str, str]) -> str:
        """Lazy mode: the roadmap is the only thing built here. Questions are generated later,
        one concept per job (see ConceptGenerator), starting with the stages that have no
        prerequisites so the student can begin in about a minute instead of after the whole
        course has been processed."""
        if self._jobs_repo is not None:
            roots = [ids[d.name] for d in drafts if not d.prerequisites][:2] or [ids[drafts[0].name]]
            for cid in roots:
                await asyncio.to_thread(self._repo.set_concept_status, cid, "queued", None)
                await asyncio.to_thread(self._jobs_repo.enqueue_concept, cid, 5)
        return f"{len(drafts)} concepts (questions are generated stage by stage)"

    async def _run(self, course_id: str, metrics: ProcessingMetrics, job_id: str | None = None,
                   force: bool = False) -> str:
        course_started = time.perf_counter()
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
        if not force and get_settings().lazy_generation and self._jobs_repo is not None:
            existing = await asyncio.to_thread(repo.prerequisites, course_id)
            if existing:
                # A roadmap already exists: do not re-extract (that would pile up duplicate
                # concepts and orphan student progress). Use "reprocess" (force) to rebuild.
                return f"{len(existing)} concepts (roadmap kept)"
        items = await asyncio.to_thread(repo.course_outline_items, course_id)
        if not items:
            raise ValueError("Course has no content to process")
        metrics.emit("CONCEPT", "extraction_started")
        started = time.perf_counter()
        # ~one concept per 1-2 source chunks. Asking a small document for 30 concepts makes
        # the LLM invent concepts that have no source text (and so can never get questions).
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
            ids[d.name] = await asyncio.to_thread(repo.upsert_concept, course_id, d.name,
                                                  d.description, i)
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
        mapping = assign_chunks(chunk_vecs, {ids[d.name]: v for d, v in zip(drafts, cvecs)},
                                self._link_min)
        await asyncio.to_thread(repo.assign_chunk_concepts, mapping)

        if get_settings().lazy_generation:
            return await self._finish_roadmap(course_id, drafts, ids)

        total_active = 0
        failed_concepts: list[str] = []
        failed_ids: set[str] = set()
        budget_stopped: set[str] = set()
        no_work: set[str] = set()
        completed: set[str] = set()
        source_exhausted: set[str] = set()
        effective_targets: dict[str, int] = {}
        attempts_used: Counter[str] = Counter()
        accepted_by_concept: Counter[str] = Counter()
        rejection_reasons: dict[str, Counter] = {}
        concept_seconds: Counter[str] = Counter()
        stage_target = min(self._min_questions_per_stage, self._target)
        round_index = 1

        def emit_budget_exhausted(concept_name: str, concept_id: str, round_no: int) -> None:
            metrics.concept_id = concept_id
            dominant = rejection_reasons.get(concept_id, Counter()).most_common(1)
            metrics.emit(
                "QUESTION",
                "concept_stopped",
                concept_name=concept_name,
                round=round_no,
                reason="budget_exhausted",
                dominant_rejection_reason=dominant[0][0] if dominant else None,
            )

        while True:
            eligible = []
            for index, draft in enumerate(drafts, start=1):
                concept_id = ids[draft.name]
                if (
                    concept_id in failed_ids
                    or concept_id in budget_stopped
                    or concept_id in no_work
                    or concept_id in completed
                    or concept_id in source_exhausted
                    or attempts_used[concept_id] >= self._max_attempts
                ):
                    continue
                if (
                    round_index == 1
                    and accepted_by_concept[concept_id] >= stage_target
                ):
                    continue
                if (
                    round_index > 1
                    and accepted_by_concept[concept_id]
                    >= effective_targets.get(concept_id, self._target)
                ):
                    completed.add(concept_id)
                    continue
                eligible.append((index, draft, concept_id))

            if not eligible:
                if round_index == 1:
                    round_index = 2
                    continue
                break

            course_budget_hit = False
            for position, (index, draft, concept_id) in enumerate(eligible):
                remaining_attempts = self._max_attempts - attempts_used[concept_id]
                if remaining_attempts <= 0:
                    completed.add(concept_id)
                    continue

                metrics.concept_id = concept_id
                accepted_before = metrics.accepted_count
                rejected_before = metrics.rejected_count
                reasons_before = metrics.rejection_reasons.copy()
                operation_started = time.perf_counter()
                try:
                    texts = await asyncio.to_thread(repo.concept_chunks, concept_id)
                    chunks = [ChunkText(chunk_id, text) for chunk_id, text in texts]
                    effective_target = effective_targets.setdefault(
                        concept_id,
                        self._effective_target(
                            len(split_facts(chunks, self._quote_min_chars))
                        ),
                    )
                    round_target = (
                        min(stage_target, effective_target)
                        if round_index == 1
                        else effective_target
                    )
                    metrics.emit(
                        "QUESTION",
                        "concept_started",
                        concept_index=index,
                        concept_count=len(drafts),
                        round=round_index,
                        chunk_count=len(texts),
                        effective_target=effective_target,
                    )
                    elapsed_before_call = time.perf_counter() - operation_started
                    concept_remaining = (
                        self._concept_time_budget_seconds
                        - concept_seconds[concept_id]
                        - elapsed_before_call
                    )
                    course_remaining = (
                        self._course_time_budget_seconds
                        - (time.perf_counter() - course_started)
                        if self._course_time_budget_seconds > 0
                        else None
                    )
                    concepts_left = max(1, len(eligible) - position)
                    course_share = (
                        course_remaining / concepts_left
                        if course_remaining is not None
                        else None
                    )
                    if concept_remaining <= 0 or (
                        course_remaining is not None and course_remaining <= 0
                    ):
                        concept_seconds[concept_id] += time.perf_counter() - operation_started
                        budget_stopped.add(concept_id)
                        emit_budget_exhausted(draft.name, concept_id, round_index)
                        if course_remaining is not None and course_remaining <= 0:
                            course_budget_hit = True
                            for _, later_draft, later_id in eligible[position + 1 :]:
                                budget_stopped.add(later_id)
                                emit_budget_exhausted(
                                    later_draft.name, later_id, round_index
                                )
                            break
                        continue

                    allowed_seconds = min(
                        value
                        for value in (concept_remaining, course_share)
                        if value is not None
                    )
                    call_started = time.perf_counter()

                    async def on_progress(
                        concept_id=concept_id,
                        operation_started=operation_started,
                        call_started=call_started,
                        allowed_seconds=allowed_seconds,
                    ) -> bool:
                        await touch_job_if_due()
                        now = time.perf_counter()
                        concept_elapsed = (
                            concept_seconds[concept_id] + now - operation_started
                        )
                        course_elapsed = now - course_started
                        return (
                            concept_elapsed >= self._concept_time_budget_seconds
                            or (
                                self._course_time_budget_seconds > 0
                                and course_elapsed >= self._course_time_budget_seconds
                            )
                            or now - call_started >= allowed_seconds
                        )

                    pipeline_method = self._pipe.generate_for_concept
                    try:
                        parameters = inspect.signature(pipeline_method).parameters.values()
                        supports_progress = any(
                            parameter.name == "on_progress"
                            or parameter.kind == inspect.Parameter.VAR_KEYWORD
                            for parameter in parameters
                        )
                    except (TypeError, ValueError):
                        supports_progress = False

                    round_attempts = min(self._round_attempts, remaining_attempts)
                    pipeline_args = (
                        concept_id,
                        draft.name,
                        draft.description,
                        chunks,
                        round_target,
                        round_attempts,
                        metrics,
                    )
                    if supports_progress:
                        report = await pipeline_method(
                            *pipeline_args, on_progress=on_progress
                        )
                    else:
                        report = await pipeline_method(*pipeline_args)
                except Exception as exc:  # noqa: BLE001 - isolate failures to one concept
                    concept_seconds[concept_id] += time.perf_counter() - operation_started
                    duration_ms = (time.perf_counter() - operation_started) * 1000
                    metrics.add_stage_duration("question_pipeline", duration_ms)
                    metrics.concept_id = concept_id
                    metrics.emit(
                        "QUESTION",
                        "concept_failed",
                        concept_name=draft.name,
                        round=round_index,
                        duration_ms=round(duration_ms, 1),
                        error_type=type(exc).__name__,
                    )
                    failed_concepts.append(draft.name)
                    failed_ids.add(concept_id)
                    continue

                elapsed = time.perf_counter() - operation_started
                concept_seconds[concept_id] += elapsed
                duration_ms = elapsed * 1000
                metrics.add_stage_duration("question_pipeline", duration_ms)
                metrics.concept_id = concept_id
                attempts_used[concept_id] += report.attempts
                accepted_by_concept[concept_id] += report.active
                total_active += report.active
                if report.stop_reason == "concept_exhausted":
                    source_exhausted.add(concept_id)
                    metrics.emit(
                        "QUESTION",
                        "concept_exhausted",
                        concept_name=draft.name,
                        accepted_count=accepted_by_concept[concept_id],
                        attempts=attempts_used[concept_id],
                        streak=report.exhaustion_streak,
                        reason=report.exhaustion_reason,
                    )
                rejection_reasons.setdefault(concept_id, Counter()).update(
                    report.reasons
                )
                target_met = report.target_met or (
                    accepted_by_concept[concept_id] >= round_target
                )
                if target_met and (
                    round_index > 1 or round_target >= self._target
                ):
                    completed.add(concept_id)
                elif report.attempts == 0 and not target_met:
                    no_work.add(concept_id)
                elif attempts_used[concept_id] >= self._max_attempts:
                    completed.add(concept_id)

                concept_hit = (
                    concept_seconds[concept_id] >= self._concept_time_budget_seconds
                )
                course_hit = (
                    self._course_time_budget_seconds > 0
                    and time.perf_counter() - course_started
                    >= self._course_time_budget_seconds
                )
                slice_hit = (
                    time.perf_counter() - call_started >= allowed_seconds
                )
                if not target_met and (concept_hit or course_hit or slice_hit):
                    emit_budget_exhausted(draft.name, concept_id, round_index)
                    if concept_hit:
                        budget_stopped.add(concept_id)
                    if course_hit:
                        course_budget_hit = True
                        for _, later_draft, later_id in eligible[position + 1 :]:
                            budget_stopped.add(later_id)
                            emit_budget_exhausted(
                                later_draft.name, later_id, round_index
                            )
                metrics.emit(
                    "QUESTION",
                    "concept_completed",
                    concept_index=index,
                    concept_count=len(drafts),
                    round=round_index,
                    duration_ms=round(duration_ms, 1),
                    attempts=report.attempts,
                    accepted_count=metrics.accepted_count - accepted_before,
                    rejected_count=metrics.rejected_count - rejected_before,
                    db_duration_ms=round(report.db_duration_ms, 1),
                    rejection_reasons={
                        reason: count - reasons_before[reason]
                        for reason, count in metrics.rejection_reasons.items()
                        if count > reasons_before[reason]
                    },
                )
                await touch_job_if_due()
                if course_budget_hit:
                    break

            if course_budget_hit:
                break
            round_index += 1

        if len(failed_concepts) == len(drafts):
            raise RuntimeError("All concepts failed: " + ", ".join(failed_concepts))
        summary = f"{len(drafts)} concepts, {total_active} new verified questions"
        exhausted_summaries = [
            f"{draft.name}: {accepted_by_concept[ids[draft.name]]} questions (source exhausted)"
            for draft in drafts
            if ids[draft.name] in source_exhausted
        ]
        if exhausted_summaries:
            summary += "; " + "; ".join(exhausted_summaries)
        incomplete = list(failed_concepts)
        incomplete.extend(
            draft.name for draft in drafts
            if ids[draft.name] in budget_stopped and draft.name not in incomplete
        )
        if incomplete:
            summary += f"; incomplete: {', '.join(incomplete)}"
        return summary


