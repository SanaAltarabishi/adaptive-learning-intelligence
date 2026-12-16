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

    def save(self, session_id: str, state: dict, expected_version: int) -> int:
        """Optimistic lock: a stale or duplicated request becomes a 409, never a double step."""
        with self._pool.connection() as c:
            r = c.execute(
                "update placement_sessions set state=%s::jsonb, version=version+1 "
                "where id=%s and version=%s and status='active' returning version",
                (json.dumps(state), session_id, expected_version)).fetchone()
        if not r:
            raise ConflictError("This placement step was already processed. Reload and continue.")
        return int(r["version"])

    def finish(self, session_id: str, state: dict, level: float, expected_version: int) -> None:
        with self._pool.connection() as c:
            r = c.execute(
                "update placement_sessions set state=%s::jsonb, level=%s, status='done', "
                "version=version+1, ended_at=now() where id=%s and version=%s and "
                "status='active' returning id", (json.dumps(state), level, session_id,
                                                  expected_version)).fetchone()
        if not r:
            raise ConflictError("This placement step was already processed. Reload and continue.")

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
