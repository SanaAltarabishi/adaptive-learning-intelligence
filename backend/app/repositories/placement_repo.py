import json

from psycopg.errors import UniqueViolation

from app.core.errors import ConflictError

_COLS = "id::text as id, user_id::text as user_id, course_id::text as course_id, " \
        "status, state, version, level"


class PlacementRepo:
    def __init__(self, pool) -> None:
        self._pool = pool

    def latest(self, user_id: str, course_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(f"select {_COLS} from placement_sessions where user_id=%s and "
                          "course_id=%s order by started_at desc limit 1",
                          (user_id, course_id)).fetchone()
        return dict(r) if r else None

    def has_active(self, user_id: str, course_id: str) -> bool:
        with self._pool.connection() as c:
            return c.execute("select 1 from placement_sessions where user_id=%s and "
                             "course_id=%s and status='active'",
                             (user_id, course_id)).fetchone() is not None

    def get(self, session_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(f"select {_COLS} from placement_sessions where id=%s",
                          (session_id,)).fetchone()
        return dict(r) if r else None

    def items(self, course_id: str) -> list[dict]:
        """The frozen test of the course, in order. Empty until the course finished generating it."""
        with self._pool.connection() as c:
            rows = c.execute(
                "select position, concept_id::text as concept_id, question_id::text as question_id "
                "from placement_items where course_id=%s order by position", (course_id,)
            ).fetchall()
        return [dict(r) for r in rows]

    def create(self, user_id: str, course_id: str, state: dict) -> dict:
        try:
            with self._pool.connection() as c:
                r = c.execute(
                    f"insert into placement_sessions (user_id, course_id, state) "
                    f"values (%s,%s,%s::jsonb) returning {_COLS}",
                    (user_id, course_id, json.dumps(state))).fetchone()
            return dict(r)
        except UniqueViolation:  # double tap on "Start": hand back the running one
            existing = self.latest(user_id, course_id)
            if existing:
                return existing
            raise

    def submit(self, session_id: str, user_id: str, course_id: str, state: dict, level: float,
               results: list, expected_version: int) -> None:
        """Result and session in ONE transaction. The version check makes a duplicated or
        concurrent submit a ConflictError, never a second result."""
        with self._pool.connection() as c:
            with c.transaction():
                done = c.execute(
                    "update placement_sessions set state=%s::jsonb, level=%s, status='done', "
                    "version=version+1, ended_at=now() where id=%s and version=%s and "
                    "status='active' returning id", (json.dumps(state), level, session_id,
                                                      expected_version)).fetchone()
                if not done:
                    raise ConflictError("This placement test was already submitted.")
                for r in results:
                    c.execute(
                        "insert into placement_concept_results (user_id, course_id, concept_id, "
                        "session_id, tested, correct, total, score, p_init) "
                        "values (%s,%s,%s,%s,%s,%s,%s,%s,%s) "
                        "on conflict (user_id, concept_id) do update set session_id=excluded.session_id, "
                        "tested=excluded.tested, correct=excluded.correct, total=excluded.total, "
                        "score=excluded.score, p_init=excluded.p_init, created_at=now()",
                        (user_id, course_id, r.concept_id, session_id, r.tested, r.correct,
                         r.total, r.score, r.p_init))

    def results(self, user_id: str, course_id: str) -> list[dict]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select r.concept_id::text as concept_id, k.name, r.tested, r.correct, r.total, "
                "r.score, r.p_init from placement_concept_results r "
                "join concepts k on k.id = r.concept_id "
                "where r.user_id=%s and r.course_id=%s order by k.order_index, k.name",
                (user_id, course_id)).fetchall()
        return [dict(r) for r in rows]

    def skip(self, user_id: str, course_id: str) -> None:
        """Marks the running test as skipped, or records a skip if none was started."""
        with self._pool.connection() as c:
            with c.transaction():
                done = c.execute(
                    "update placement_sessions set status='skipped', ended_at=now() "
                    "where user_id=%s and course_id=%s and status='active' returning id",
                    (user_id, course_id)).fetchone()
                if not done:
                    try:
                        c.execute("insert into placement_sessions (user_id, course_id, status, "
                                  "state, ended_at) values (%s,%s,'skipped','{}'::jsonb, now())",
                                  (user_id, course_id))
                    except UniqueViolation:
                        pass
