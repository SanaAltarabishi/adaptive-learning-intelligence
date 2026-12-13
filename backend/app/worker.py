

"""Background worker. Run:  python -m app.worker   (from the backend folder)"""
import asyncio
import logging

from psycopg import OperationalError
from psycopg_pool import PoolTimeout

from app.api.deps import (
    close_llm_providers,
    get_concept_generator,
    get_content_repo,
    get_course_processor,
    get_generation_llm,
    get_jobs_repo,
)
from app.core.config import get_settings
from app.core.logging import setup_logging

log = logging.getLogger("worker")


async def handle(kind: str, payload: dict, job_id: str) -> None:
    if kind == "process_course":
        await get_course_processor().process_course(
            payload["course_id"], job_id, bool(payload.get("force")))
    elif kind == "generate_concept":
        await get_concept_generator().generate(payload["concept_id"], job_id)
    else:
        raise ValueError(f"Unknown job kind: {kind}")


async def main() -> None:
    s = get_settings()
    setup_logging(s.log_level)
    jobs = get_jobs_repo()
    try:
        get_generation_llm()
        try:  # best effort: a DB hiccup here must not stop the worker from starting
            recovered = await asyncio.to_thread(get_content_repo().requeue_orphaned_concepts)
        except Exception:  # noqa: BLE001
            log.warning("could not recover orphaned concepts", exc_info=True)
            recovered = 0
        log.info("Worker started (recovered %s orphaned concepts)", recovered)
        poll_backoff_seconds = 2
        while True:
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
                await asyncio.sleep(poll_backoff_seconds)
                poll_backoff_seconds = min(poll_backoff_seconds * 2, 60)
                continue
            poll_backoff_seconds = 2
            if job is None:
                await asyncio.sleep(s.worker_poll_seconds)
                continue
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
            except Exception as exc:  # noqa: BLE001 - worker must survive any job failure
                retrying = job["attempts"] < s.job_max_attempts
                log.error(
                    "[JOB] failed job_id=%s course_id=%s attempt=%s error_type=%s retrying=%s",
                    job["id"],
                    course_id,
                    job["attempts"],
                    type(exc).__name__,
                    retrying,
                )
                await asyncio.to_thread(jobs.fail, job["id"], str(exc)[:500], s.job_max_attempts)
                if retrying:
                    log.info(
                        "[JOB] retry_scheduled job_id=%s course_id=%s next_attempt=%s",
                        job["id"],
                        course_id,
                        job["attempts"] + 1,
                    )
    finally:
        await close_llm_providers()


if __name__ == "__main__":
    asyncio.run(main())


