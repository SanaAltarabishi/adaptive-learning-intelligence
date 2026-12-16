from psycopg.errors import UniqueViolation

_COLS = ("id::text, user_id::text, concept_id::text, status, attempts, correct, "
         "kind, start_p")


class QuizRepo:
    def __init__(self, pool) -> None:
        self._pool = pool

    def active_session(self, user_id: str, concept_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(f"select {_COLS} from quiz_sessions where user_id=%s and "
                          "concept_id=%s and status='active' order by started_at desc limit 1",
                          (user_id, concept_id)).fetchone()
        return dict(r) if r else None

    def create_session(self, user_id: str, concept_id: str, start_p: float = 0.2,
                       kind: str = "quiz") -> dict:
        """kind: 'quiz' (earn mastery) or 'review' (3 questions after mastery).
        start_p: the student's level when the session began (start of the difficulty staircase).
        A partial unique index allows one active session per student+stage; a race returns it."""
        try:
            with self._pool.connection() as c:
                r = c.execute(
                    "insert into quiz_sessions (user_id, concept_id, start_p, kind) "
                    f"values (%s,%s,%s,%s) returning {_COLS}",
                    (user_id, concept_id, start_p, kind)).fetchone()
            return dict(r)
        except UniqueViolation:
            existing = self.active_session(user_id, concept_id)
            if existing:
                return existing
            raise


    def finish(self, session_id: str, status: str, stars: int) -> None:
        with self._pool.connection() as c:
            c.execute("update quiz_sessions set status=%s, stars=%s, ended_at=now() where id=%s",
                      (status, stars, session_id))

