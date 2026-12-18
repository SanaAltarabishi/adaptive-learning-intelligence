import asyncio
import time
from types import SimpleNamespace

import app.worker as worker


class _Jobs:
    def __init__(self):
        self.done, self.failed = [], []

    def complete(self, job_id):
        self.done.append(job_id)

    def fail(self, job_id, error, max_attempts):
        self.failed.append((job_id, error))


def _job(i, kind="generate_concept"):
    return {"id": i, "kind": kind, "payload": {"concept_id": f"c{i}"}, "attempts": 1}


def test_two_jobs_run_in_parallel_and_free_their_slots(monkeypatch):
    async def slow(kind, payload, job_id):
        await asyncio.sleep(0.2)

    monkeypatch.setattr(worker, "handle", slow)
    settings = SimpleNamespace(job_max_attempts=3)
    jobs = _Jobs()

    async def scenario():
        slots = asyncio.Semaphore(2)
        await slots.acquire()
        await slots.acquire()                       # both slots busy
        started = time.perf_counter()
        await asyncio.gather(*(worker._run_job(_job(i), settings, jobs, slots) for i in (1, 2)))
        return time.perf_counter() - started, slots

    elapsed, slots = asyncio.run(scenario())
    assert elapsed < 0.35                           # parallel (sequential would be ~0.4s)
    assert jobs.done == [1, 2]
    assert slots._value == 2                        # both slots released


def test_a_failing_job_is_recorded_and_still_releases_its_slot(monkeypatch):
    async def boom(kind, payload, job_id):
        raise RuntimeError("llm down")

    monkeypatch.setattr(worker, "handle", boom)
    jobs = _Jobs()

    async def scenario():
        slots = asyncio.Semaphore(1)
        await slots.acquire()
        await worker._run_job(_job(7), SimpleNamespace(job_max_attempts=3), jobs, slots)
        return slots

    slots = asyncio.run(scenario())
    assert jobs.failed == [(7, "llm down")] and slots._value == 1
