import json

PRIORITY_LESSON = 20  # a student is looking at this lesson right now
PRIORITY_QUESTIONS = 10
PRIORITY_PREFETCH = 1


class JobsRepo:
    def __init__(self, pool) -> None:
        self._pool = pool

    def enqueue(self, kind: str, payload: dict, priority: int = 0) -> str:
        with self._pool.connection() as c:
            r = c.execute(
                "insert into jobs (kind, payload, priority) values (%s, %s::jsonb, %s) returning id",
                (kind, json.dumps(payload), priority),
            ).fetchone()
        return str(r["id"])

    def enqueue_unique(self, kind: str, payload: dict, priority: int = 0) -> str:
        course_id = payload.get("course_id")
        if course_id is None:
            return self.enqueue(kind, payload, priority)

        with self._pool.connection() as c:
            c.execute(
                "select pg_advisory_xact_lock(hashtext(%s))",
                (str(course_id),),
            )
            r = c.execute(
                "select id::text from jobs where kind=%s and payload->>'course_id'=%s "
                "and status in ('queued', 'running') order by created_at desc limit 1",
                (kind, str(course_id)),
            ).fetchone()
            if r:
                return str(r["id"])

            r = c.execute(
                "insert into jobs (kind, payload, priority) values (%s, %s::jsonb, %s) returning id",
                (kind, json.dumps(payload), priority),
            ).fetchone()

        return str(r["id"])

    @staticmethod
    def _add_concept_job(c, concept_id: str, priority: int, extra: dict) -> str | None:
        """One active generation job per concept; a queued one only gets its priority raised."""
        c.execute(
            "select pg_advisory_xact_lock(hashtext(%s))",
            (str(concept_id),),
        )

        r = c.execute(
            "select id::text, status from jobs where kind='generate_concept' "
            "and payload->>'concept_id'=%s and status in ('queued','running') "
            "order by created_at desc limit 1",
            (str(concept_id),),
        ).fetchone()

        if r:
            if r["status"] == "queued":
                c.execute(
                    "update jobs set priority = greatest(priority, %s) where id=%s",
                    (priority, r["id"]),
                )
            return None

        r = c.execute(
            "insert into jobs (kind, payload, priority) values "
            "('generate_concept', %s::jsonb, %s) returning id",
            (
                json.dumps({"concept_id": str(concept_id), **extra}),
                priority,
            ),
        ).fetchone()

        return str(r["id"])

    def enqueue_concept(
        self,
        concept_id: str,
        priority: int = 0,
        *,
        difficulty: float | None = None,
        topup: bool = False,
    ) -> str | None:
        with self._pool.connection() as c:
            if topup and self._topup_recent(c, concept_id):
                return None

            return self._add_concept_job(
                c,
                concept_id,
                priority,
                {"difficulty": difficulty, "topup": topup},
            )

    @staticmethod
    def _topup_recent(
        c,
        concept_id: str,
        cooldown_minutes: int = 10,
    ) -> bool:
        """A top-up for this concept is queued/running, or finished in the last N minutes."""
        r = c.execute(
            "select 1 from jobs where kind='generate_concept' "
            "and payload->>'concept_id'=%s and payload->>'topup'='true' "
            "and (status in ('queued','running') or "
            "     (status='done' and finished_at > now() - (%s * interval '1 minute'))) "
            "limit 1",
            (str(concept_id), cooldown_minutes),
        ).fetchone()

        return r is not None

    def enqueue_lesson(
        self, concept_id: str, priority: int = PRIORITY_LESSON
    ) -> str | None:
        """Lesson-only job (no question generation, no concept status change). One active per concept."""
        with self._pool.connection() as c:
            c.execute(
                "select pg_advisory_xact_lock(hashtext(%s))",
                (f"lesson:{concept_id}",),
            )

            r = c.execute(
                "select id::text from jobs where kind='generate_lesson' "
                "and payload->>'concept_id'=%s and status in ('queued','running') limit 1",
                (str(concept_id),),
            ).fetchone()

            if r:
                return None

            ins = c.execute(
                "insert into jobs (kind, payload, priority) values "
                "('generate_lesson', %s::jsonb, %s) returning id",
                (json.dumps({"concept_id": str(concept_id)}), priority),
            ).fetchone()

        return str(ins["id"])

    def enqueue_placement_probe(self, concept_id: str, priority: int = 0) -> str | None:
        with self._pool.connection() as c:
            return self._add_concept_job(
                c,
                concept_id,
                priority,
                {"placement_probe": True},
            )

    def enqueue_concepts_batch(
        self,
        items: list[tuple[str, int]],
        *,
        mark_concepts_queued: bool = False,
    ) -> list[str]:
        if not items:
            return []

        queued_ids: list[str] = []

        with self._pool.connection() as c:
            if mark_concepts_queued:
                c.execute(
                    "update concepts set content_status='queued', content_error=null "
                    "where id = any(%s::uuid[])",
                    ([cid for cid, _ in items],),
                )

            extra = {"difficulty": None, "topup": False}

            for concept_id, priority in items:
                if self._add_concept_job(c, concept_id, priority, extra):
                    queued_ids.append(str(concept_id))

        return queued_ids

    def claim_next(self) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "update jobs set status='running', started_at=now(), heartbeat_at=now(), "
                "attempts=attempts+1 "
                "where id = (select id from jobs where status='queued' and run_after <= now() "
                "order by priority desc, created_at for update skip locked limit 1) "
                "returning id, kind, payload, attempts"
            ).fetchone()

        return dict(r) if r else None

    def touch(self, job_id) -> None:
        with self._pool.connection() as c:
            c.execute(
                "update jobs set heartbeat_at=now() where id=%s and status='running'",
                (job_id,),
            )

    def complete(self, job_id) -> None:
        with self._pool.connection() as c:
            c.execute(
                "update jobs set status='done', finished_at=now(), last_error=null "
                "where id=%s",
                (job_id,),
            )

    def fail(self, job_id, error: str, max_attempts: int) -> None:
        with self._pool.connection() as c:
            c.execute(
                "update jobs set last_error=%s, finished_at=now(), "
                "status = case when attempts >= %s then 'failed' else 'queued' end, "
                "run_after = now() + (interval '30 seconds' * attempts) where id=%s",
                (error, max_attempts, job_id),
            )

    def requeue_stale(self, minutes: int) -> int:
        with self._pool.connection() as c:
            return c.execute(
                "update jobs set status='queued' where status='running' "
                "and coalesce(heartbeat_at, started_at) < "
                "now() - (%s * interval '1 minute')",
                (minutes,),
            ).rowcount

    def cancel_course_jobs(self, course_id: str) -> int:
        with self._pool.connection() as c:
            return c.execute(
                "update jobs set status='failed', last_error='course deleted', finished_at=now() "
                "where status='queued' and (payload->>'course_id' = %s or payload->>'concept_id' in "
                "(select id::text from concepts where course_id=%s))",
                (course_id, course_id),
            ).rowcount
