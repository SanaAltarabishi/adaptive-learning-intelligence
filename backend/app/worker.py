"""Background worker. Run:  python -m app.worker   (from the backend folder)"""

import asyncio
import os
import logging

from psycopg import OperationalError
from psycopg_pool import PoolTimeout

from app.api.deps import (
    get_embedder,
    close_llm_providers,
    get_concept_generator,
    get_content_repo,
    get_course_processor,
    get_generation_llm,
    get_jobs_repo,
    get_learning_plan_repo,
    get_lesson_service,
    get_repo,
    get_study_plan_generator,
)
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.db.pool import close_pool

log = logging.getLogger("worker")


async def _handle_generate_plan(payload: dict) -> None:
    user_id = payload["user_id"]
    course_id = payload["course_id"]
    reason = payload.get("reason")
    goal = payload.get("goal")
    daily_minutes = payload.get("daily_minutes")

    repo = get_repo()
    plans = get_learning_plan_repo()
    settings = get_settings()

    def _load():
        course = repo.course_info(user_id, course_id)
        bundle = repo.profile_bundle(user_id, course_id, limit=1)
        mastery = bundle["mastery"]
        mastered = bundle["mastered"]
        concepts = [
            {
                "id": concept["id"],
                "name": concept["name"],
                "description": concept["description"],
                "p_known": mastery.get(concept["id"], (settings.bkt_p_init, 0))[0],
                "attempts": mastery.get(concept["id"], (settings.bkt_p_init, 0))[1],
                "mastered": concept["id"] in mastered,
            }
            for concept in bundle["concepts"]
        ]
        return course, concepts

    course, concepts = await asyncio.to_thread(_load)
    content = await get_study_plan_generator().generate(
        course["title"],
        course["language"],
        concepts,
        reason,
        goal=goal,
        daily_minutes=daily_minutes,
    )
    await asyncio.to_thread(
        plans.create_draft,
        user_id,
        course_id,
        reason,
        content,
        goal=goal,
        daily_minutes=daily_minutes,
        max_per_day=settings.study_plan_max_revisions_per_day,
    )


async def handle(kind: str, payload: dict, job_id: str) -> None:
    if kind == "process_course":
        await get_course_processor().process_course(
            payload["course_id"], job_id, bool(payload.get("force"))
        )
    elif kind == "generate_concept":
        await get_concept_generator().generate(
            payload["concept_id"],
            job_id,
            preferred_difficulty=payload.get("difficulty"),
            topup=bool(payload.get("topup")),
            placement_probe=bool(payload.get("placement_probe")),
        )
    elif kind == "generate_lesson":
        await get_lesson_service().ensure_base_lesson(payload["concept_id"])
    elif kind == "generate_plan":
        await _handle_generate_plan(payload)
    else:
        raise ValueError(f"Unknown job kind: {kind}")


async def _settle_placement(job: dict) -> None:
    """A level-test question job ended (done, failed or queued for retry): let the course
    become ready / failed as soon as its whole test is available."""
    payload = job["payload"]
    if job["kind"] != "generate_concept" or not payload.get("placement_probe"):
        return
    try:
        repo = get_content_repo()
        info = await asyncio.to_thread(repo.concept_course_and_name, payload["concept_id"])
        if info:
            await asyncio.to_thread(repo.finalize_course_readiness, info["course_id"], None)
    except Exception:  # noqa: BLE001 - the next job (or a retry) settles it
        log.warning("[JOB] could not settle placement readiness job_id=%s", job["id"], exc_info=True)


async def _run_job(job: dict, s, jobs, slots: asyncio.Semaphore) -> None:
    course_id = job["payload"].get("course_id")
    log.info(
        "[JOB] started job_id=%s course_id=%s attempt=%s/%s kind=%s",
        job["id"],
        course_id,
        job["attempts"],
        s.job_max_attempts,
        job["kind"],
    )
    try:
        await handle(job["kind"], job["payload"], str(job["id"]))
        await asyncio.to_thread(jobs.complete, job["id"])
    except Exception as exc:  # noqa: BLE001
        retrying = job["attempts"] < s.job_max_attempts
        log.error(
            "[JOB] failed job_id=%s course_id=%s attempt=%s error_type=%s retrying=%s",
            job["id"],
            course_id,
            job["attempts"],
            type(exc).__name__,
            retrying,
        )
        try:
            await asyncio.to_thread(
                jobs.fail, job["id"], str(exc)[:500], s.job_max_attempts
            )
        except Exception:  # noqa: BLE001
            log.exception("[JOB] could not record failure job_id=%s", job["id"])
        if retrying:
            log.info(
                "[JOB] retry_scheduled job_id=%s course_id=%s next_attempt=%s",
                job["id"],
                course_id,
                job["attempts"] + 1,
            )
    finally:
        await _settle_placement(job)
        slots.release()


def lower_priority() -> None:
    """Run below normal priority so the API, Ollama and the browser on the same machine are
    not starved while the worker embeds or waits for the model."""
    try:
        if os.name == "nt":
            import ctypes

            below_normal = 0x00004000
            ctypes.windll.kernel32.SetPriorityClass(
                ctypes.windll.kernel32.GetCurrentProcess(), below_normal)
        else:
            os.nice(5)
    except Exception:  # noqa: BLE001 - purely an optimisation
        log.debug("could not lower the worker priority", exc_info=True)


async def main() -> None:
    s = get_settings()
    setup_logging(s.log_level)
    lower_priority()
    jobs = get_jobs_repo()
    running: set[asyncio.Task] = set()
    try:
        get_generation_llm()
        # Load the embedding model now, not inside the first job (it took ~40 s there).
        await asyncio.to_thread(get_embedder().embed_query, "warm up")
        try:
            recovered = await asyncio.to_thread(
                get_content_repo().requeue_orphaned_concepts
            )
        except Exception:  # noqa: BLE001
            log.warning("could not recover orphaned concepts", exc_info=True)
            recovered = 0
        log.info("Worker started (recovered %s orphaned concepts)", recovered)
        poll_backoff_seconds = 2
        slots = asyncio.Semaphore(max(1, int(getattr(s, "worker_concurrency", 1))))
        while True:
            await slots.acquire()
            try:
                await asyncio.to_thread(jobs.requeue_stale, s.job_stale_minutes)
                job = await asyncio.to_thread(jobs.claim_next)
            except Exception as exc:
                if isinstance(exc, PoolTimeout):
                    error_type = "psycopg_pool.PoolTimeout"
                elif isinstance(exc, OperationalError):
                    error_type = "psycopg.OperationalError"
                else:
                    error_type = f"{type(exc).__module__}.{type(exc).__name__}"
                log.exception(
                    "[WORKER] poll_failed error_type=%s retry_in_seconds=%s",
                    error_type,
                    poll_backoff_seconds,
                )
                slots.release()
                await asyncio.sleep(poll_backoff_seconds)
                poll_backoff_seconds = min(poll_backoff_seconds * 2, 60)
                continue
            poll_backoff_seconds = 2
            if job is None:
                slots.release()
                await asyncio.sleep(s.worker_poll_seconds)
                continue
            task = asyncio.create_task(_run_job(job, s, jobs, slots))
            running.add(task)
            task.add_done_callback(running.discard)
    finally:
        if running:
            await asyncio.gather(*running, return_exceptions=True)
        await close_llm_providers()
        close_pool()


if __name__ == "__main__":
    asyncio.run(main())
