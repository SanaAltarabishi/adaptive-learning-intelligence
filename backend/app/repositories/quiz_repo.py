class QuizRepo:
    def __init__(self, pool) -> None:
        self._pool = pool

    def active_session(self, user_id: str, concept_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute("select id::text, user_id::text, concept_id::text, status, attempts, correct "
                          "from quiz_sessions where user_id=%s and concept_id=%s and status='active' "
                          "order by started_at desc limit 1", (user_id, concept_id)).fetchone()
        return dict(r) if r else None

    def create_session(self, user_id: str, concept_id: str) -> dict:
        with self._pool.connection() as c:
            r = c.execute("insert into quiz_sessions (user_id, concept_id) values (%s,%s) "
                          "returning id::text, user_id::text, concept_id::text, status, attempts, correct",
                          (user_id, concept_id)).fetchone()
        return dict(r)

    def get_session(self, session_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute("select id::text, user_id::text, concept_id::text, status, attempts, correct, stars "
                          "from quiz_sessions where id=%s", (session_id,)).fetchone()
        return dict(r) if r else None

    def asked_question_ids(self, session_id: str) -> set[str]:
        with self._pool.connection() as c:
            rows = c.execute("select question_id::text as q from attempts where session_id=%s",
                             (session_id,)).fetchall()
        return {r["q"] for r in rows}

    def finish(self, session_id: str, status: str, stars: int) -> None:
        with self._pool.connection() as c:
            c.execute("update quiz_sessions set status=%s, stars=%s, ended_at=now() where id=%s",
                      (status, stars, session_id))
