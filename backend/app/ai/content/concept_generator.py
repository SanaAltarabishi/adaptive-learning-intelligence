"""Generates the base micro-lesson + verified questions of ONE concept (one stage).

Generating the base lesson as Step 1 inside the sequential worker ensures:
1. The student sees the lesson immediately upon entering the stage without clicking or waiting.
2. Lesson generation and question generation NEVER compete for Ollama simultaneously.
"""

import asyncio
import logging
import time

from app.ai.content.question_pipeline import ChunkText, QuestionPipeline
from app.core.config import get_settings
from app.learning.lesson_service import extract_objectives

log = logging.getLogger("concept_generator")


def plan_for_level(level: float, base_target: int, min_ready: int) -> tuple[float, int]:
    """(starting difficulty, number of questions) for a stage, from the level-test result.
    An expert gets fewer and deeper questions, a beginner more and easier ones."""
    if level >= 0.67:
        return 0.7, max(min_ready, round(base_target * 0.6))
    if level >= 0.34:
        return 0.5, max(min_ready, round(base_target * 0.85))
    return 0.3, base_target


class ConceptGenerator:
    def __init__(
        self,
        pipeline: QuestionPipeline,
        content_repo,
        jobs_repo=None,
        lesson_service=None,
        *,
        target: int | None = None,
        max_attempts: int | None = None,
        time_budget_seconds: int | None = None,
        min_ready: int | None = None,
    ) -> None:
        s = get_settings()
        self._pipe, self._repo, self._jobs = pipeline, content_repo, jobs_repo
        self._lessons = lesson_service
        self._target = s.stage_target_questions if target is None else target
        self._max_attempts = (
            s.stage_max_attempts if max_attempts is None else max_attempts
        )
        self._budget = (
            s.stage_time_budget_seconds
            if time_budget_seconds is None
            else time_budget_seconds
        )
        self._min_ready = s.min_questions_per_stage if min_ready is None else min_ready
        self._probe_target = s.placement_probe_target
        self._probe_attempts = s.placement_probe_max_attempts
        self._batch_size = s.question_batch_size

    async def generate(
        self,
        concept_id: str,
        job_id: str | None = None,
        *,
        preferred_difficulty: float | None = None,
        topup: bool = False,
        placement_probe: bool = False,
    ) -> str:
        info = await asyncio.to_thread(self._repo.concept_course_and_name, concept_id)
        if info is None:
            return "concept no longer exists"
        if not topup:
            await asyncio.to_thread(
                self._repo.set_concept_status, concept_id, "generating", None
            )
        started = time.monotonic()
        last_touch = 0.0

        opened = False

        async def on_progress() -> bool:
            nonlocal last_touch, opened
            now = time.monotonic()
            if not opened and not topup and not placement_probe:
                # Open the stage as soon as it has enough questions; the rest keep arriving.
                if (
                    await asyncio.to_thread(self._repo.count_active, concept_id)
                    >= self._min_ready
                ):
                    opened = True
                    await asyncio.to_thread(
                        self._repo.set_concept_status, concept_id, "ready", None
                    )
            if self._jobs is not None and job_id and now - last_touch >= 20:
                last_touch = now
                await asyncio.to_thread(self._jobs.touch, job_id)
            return now - started >= self._budget

        try:
            # Step 1: Prepare base micro-lesson before questions (no competing Ollama calls)
            objectives: list[str] = []
            if not topup and not placement_probe and self._lessons is not None:
                try:
                    lesson = await self._lessons.ensure_base_lesson(concept_id)
                    objectives = extract_objectives(lesson.content) if lesson else []
                except (
                    Exception
                ) as exc:  # noqa: BLE001 - never fail stage if lesson fails
                    log.warning(
                        "Pre-generating lesson for %s failed: %s", concept_id, exc
                    )
                if self._jobs is not None and job_id:
                    last_touch = time.monotonic()
                    await asyncio.to_thread(self._jobs.touch, job_id)

            if not objectives and self._lessons is not None:
                try:  # top-ups / probes: stay aligned with the lesson the student already has
                    objectives = await self._lessons.cached_objectives(concept_id)
                except Exception:  # noqa: BLE001
                    objectives = []
            description = info["description"] or ""
            if objectives:
                description += (
                    "\nLearning objectives taught in the lesson (test these):\n"
                    + "\n".join(f"- {o}" for o in objectives)
                )
            texts = await asyncio.to_thread(self._repo.concept_chunks, concept_id)
            chunks = [ChunkText(i, t) for i, t in texts]
            if placement_probe:
                target = self._probe_target
                attempts = self._probe_attempts
            elif topup:
                _s = get_settings()
                active_now = await asyncio.to_thread(
                    self._repo.count_active, concept_id
                )
                cap = int(getattr(_s, "stage_topup_max_total", 30))

                if active_now >= cap:
                    return f"{info['name']}: top-up skipped ({active_now} questions)"

                target = min(
                    cap,
                    active_now + int(getattr(_s, "stage_topup_batch", 6)),
                )
                attempts = 10
            else:
                target = self._target
                attempts = self._max_attempts
                level = None
                if preferred_difficulty is None:
                    level_of = getattr(self._repo, "placement_level_for_concept", None)
                    level = (
                        await asyncio.to_thread(level_of, concept_id)
                        if level_of
                        else None
                    )
                if level is not None:
                    preferred_difficulty, target = plan_for_level(
                        level, self._target, self._min_ready
                    )

            extra: dict = {}
            if preferred_difficulty is not None:
                extra["preferred_difficulty"] = preferred_difficulty
            if getattr(self._pipe, "SUPPORTS_BATCH", False):
                extra["batch_size"] = min(self._batch_size, target)

            report = await self._pipe.generate_for_concept(
                concept_id,
                info["name"],
                description,
                chunks,
                target,
                attempts,
                None,
                on_progress=on_progress,
                **extra,
            )
            have = await asyncio.to_thread(self._repo.count_active, concept_id)
            log.info(
                "concept %s (%s): %s valid, %s rejected, %s attempts, %.0fs, stop=%s, rejected_for=%s",
                info["name"],
                "level test" if placement_probe else "stage",
                have,
                getattr(report, "rejected", 0),
                getattr(report, "attempts", 0),
                time.monotonic() - started,
                getattr(report, "exhaustion_reason", None)
                or getattr(report, "stop_reason", None),
                dict(getattr(report, "reasons", {}) or {}),
            )
        except Exception as exc:  # noqa: BLE001
            if not topup and not opened:  # an opened stage stays usable
                await asyncio.to_thread(
                    self._repo.set_concept_status,
                    concept_id,
                    "failed",
                    f"{type(exc).__name__}: {exc}"[:300],
                )
            raise

        if topup:
            return f"{info['name']}: top-up, now {have} questions"
        if have >= self._min_ready:
            await asyncio.to_thread(
                self._repo.set_concept_status, concept_id, "ready", None
            )
            return f"{info['name']}: {have} questions"
        if placement_probe and have > 0:
            await asyncio.to_thread(
                self._repo.set_concept_status, concept_id, "pending", None
            )
            return f"{info['name']}: placement probe ready ({have} questions)"
        reason = (
            report.exhaustion_reason
            or report.stop_reason
            or "not_enough_valid_questions"
        )
        await asyncio.to_thread(
            self._repo.set_concept_status,
            concept_id,
            "failed",
            f"only {have} verified questions ({reason})",
        )
        return f"{info['name']}: failed ({have} questions, {reason})"
