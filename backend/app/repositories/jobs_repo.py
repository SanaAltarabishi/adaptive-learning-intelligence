import json


class JobsRepo:
    def __init__(self, pool) -> None:
        self._pool = pool

    def enqueue(self, kind: str, payload: dict) -> str:
        with self._pool.connection() as c:
            r = c.execute("insert into jobs (kind, payload) values (%s, %s::jsonb) returning id",
                          (kind, json.dumps(payload))).fetchone()
        return str(r["id"])

    def enqueue_unique(self, kind: str, payload: dict) -> str:
        course_id = payload.get("course_id")
        if course_id is None:
            return self.enqueue(kind, payload)

        with self._pool.connection() as c:
            c.execute("select pg_advisory_xact_lock(hashtext(%s))", (str(course_id),))
            r = c.execute(
                "select id::text from jobs where kind=%s and payload->>'course_id'=%s "
                "and status in ('queued', 'running') order by created_at desc limit 1",
                (kind, str(course_id)),
            ).fetchone()
            if r:
                return str(r["id"])
            r = c.execute(
                "insert into jobs (kind, payload) values (%s, %s::jsonb) returning id",
                (kind, json.dumps(payload)),
            ).fetchone()
        return str(r["id"])

    def enqueue_concept(self, concept_id: str, priority: int = 0) -> str | None:
        """One generation job per concept. Returns the job id, or None if one is already
        queued/running (a student request still bumps the priority of a queued prefetch)."""
        with self._pool.connection() as c:
            c.execute("select pg_advisory_xact_lock(hashtext(%s))", (str(concept_id),))
            r = c.execute(
                "select id::text, status from jobs where kind='generate_concept' "
                "and payload->>'concept_id'=%s and status in ('queued','running') "
                "order by created_at desc limit 1", (str(concept_id),)).fetchone()
            if r:
                if r["status"] == "queued":
                    c.execute("update jobs set priority = greatest(priority, %s) where id=%s",
                              (priority, r["id"]))
                return None
            r = c.execute(
                "insert into jobs (kind, payload, priority) values "
                "('generate_concept', %s::jsonb, %s) returning id",
                (json.dumps({"concept_id": str(concept_id)}), priority)).fetchone()
        return str(r["id"])

    def claim_next(self) -> dict | None:
        """Atomically take one due job; SKIP LOCKED lets several workers coexist safely."""
        with self._pool.connection() as c:
            r = c.execute(
                "update jobs set status='running', started_at=now(), heartbeat_at=now(), "
                "attempts=attempts+1 "
                "where id = (select id from jobs where status='queued' and run_after <= now() "
                "order by priority desc, created_at for update skip locked limit 1) "
                "returning id, kind, payload, attempts").fetchone()
        return dict(r) if r else None

    def touch(self, job_id) -> None:
        with self._pool.connection() as c:
            c.execute("update jobs set heartbeat_at=now() where id=%s and status='running'",
                      (job_id,))

    def complete(self, job_id) -> None:
        with self._pool.connection() as c:
            c.execute("update jobs set status='done', finished_at=now(), last_error=null "
                      "where id=%s", (job_id,))

    def fail(self, job_id, error: str, max_attempts: int) -> None:
        with self._pool.connection() as c:
            c.execute(
                "update jobs set last_error=%s, finished_at=now(), "
                "status = case when attempts >= %s then 'failed' else 'queued' end, "
                "run_after = now() + (interval '30 seconds' * attempts) where id=%s",
                (error, max_attempts, job_id))

    def requeue_stale(self, minutes: int) -> int:
        with self._pool.connection() as c:
            return c.execute(
                "update jobs set status='queued' where status='running' "
                "and coalesce(heartbeat_at, started_at) < "
                "now() - (%s * interval '1 minute')", (minutes,)).rowcount

    def latest_for_course(self, course_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select id::text, status, attempts, last_error from jobs "
                "where kind='process_course' and payload->>'course_id' = %s "
                "order by created_at desc limit 1", (course_id,)).fetchone()
        return dict(r) if r else None


