from datetime import datetime, timedelta, timezone

from app.repositories.jobs_repo import JobsRepo


class FakeConnection:
    def __init__(self, jobs):
        self.jobs = jobs

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, query, params):
        assert "coalesce(heartbeat_at, started_at)" in query
        cutoff = datetime.now(timezone.utc) - timedelta(minutes=params[0])
        requeued = 0
        for job in self.jobs:
            heartbeat = job["heartbeat_at"] or job["started_at"]
            if job["status"] == "running" and heartbeat < cutoff:
                job["status"] = "queued"
                requeued += 1
        return type("Result", (), {"rowcount": requeued})()


class FakePool:
    def __init__(self, jobs):
        self.jobs = jobs

    def connection(self):
        return FakeConnection(self.jobs)


def test_requeue_stale_uses_heartbeat_when_available():
    now = datetime.now(timezone.utc)
    jobs = [
        {"status": "running", "started_at": now - timedelta(hours=1),
         "heartbeat_at": now},
        {"status": "running", "started_at": now - timedelta(hours=1),
         "heartbeat_at": now - timedelta(hours=1)},
    ]

    requeued = JobsRepo(FakePool(jobs)).requeue_stale(minutes=10)

    assert requeued == 1
    assert [job["status"] for job in jobs] == ["running", "queued"]


