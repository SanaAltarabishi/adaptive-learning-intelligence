"""plan_quiz_repo (merged module).

"""
import json
from app.core.errors import (ConflictError, NotFoundError)
from psycopg.errors import (UniqueViolation)


# ==================== learning_plan_repo ====================
class LearningPlanRepo:
    def __init__(self, pool) -> None:
        self._pool = pool

    def current(self, user_id: str, course_id: str) -> dict | None:
        with self._pool.connection() as c:
            row = c.execute(
                "select p.id::text as id, p.status, p.reason, p.goal, p.daily_minutes, p.plan "
                "from learning_plans p join courses co on co.id=p.course_id "
                "where p.user_id=%s and p.course_id=%s and co.owner_id=%s "
                "and p.status in ('active','draft') "
                "order by p.created_at desc limit 1",
                (user_id, course_id, user_id),
            ).fetchone()
        return dict(row) if row else None

    def has_active(self, user_id: str, course_id: str) -> bool:
        with self._pool.connection() as c:
            row = c.execute(
                "select 1 from learning_plans p "
                "join courses co on co.id=p.course_id "
                "where p.user_id=%s and p.course_id=%s and co.owner_id=%s "
                "and p.status='active' limit 1",
                (user_id, course_id, user_id),
            ).fetchone()
        return row is not None


    def create_draft(
        self,
        user_id: str,
        course_id: str,
        reason: str | None,
        plan: dict,
        *,
        goal: str | None = None,
        daily_minutes: int | None = None,
        max_per_day: int = 12,
    ) -> dict:
        with self._pool.connection() as c, c.transaction():
            n = int(
                c.execute(
                    "select count(*) as n from learning_plans "
                    "where user_id=%s and course_id=%s and created_at >= current_date",
                    (user_id, course_id),
                ).fetchone()["n"]
            )
            if n >= max_per_day:
                raise ConflictError(
                    f"You have reached the limit of {max_per_day} plan revisions today."
                )
            c.execute(
                "update learning_plans set status='superseded' "
                "where user_id=%s and course_id=%s and status='draft'",
                (user_id, course_id),
            )
            row = c.execute(
                "insert into learning_plans (user_id, course_id, reason, goal, daily_minutes, plan) "
                "values (%s,%s,%s,%s,%s,%s::jsonb) "
                "returning id::text as id, status, reason, goal, daily_minutes, plan",
                (user_id, course_id, reason, goal, daily_minutes, json.dumps(plan)),
            ).fetchone()
        return dict(row)

    def accept(self, user_id: str, plan_id: str) -> dict:
        with self._pool.connection() as c, c.transaction():
            row = c.execute(
                "select p.id::text as id, p.course_id::text as course_id, "
                "p.status, p.reason, p.goal, p.daily_minutes, p.plan "
                "from learning_plans p join courses co on co.id=p.course_id "
                "where p.id=%s and p.user_id=%s and co.owner_id=%s "
                "for update of p",
                (plan_id, user_id, user_id),
            ).fetchone()
            if not row:
                raise NotFoundError("Learning plan not found")
            if row["status"] == "active":
                return {
                    "id": row["id"],
                    "status": row["status"],
                    "reason": row["reason"],
                    "goal": row["goal"],
                    "daily_minutes": row["daily_minutes"],
                    "plan": row["plan"],
                }
            if row["status"] != "draft":
                raise NotFoundError("Learning plan not found")
            c.execute(
                "update learning_plans set status='superseded' "
                "where user_id=%s and course_id=%s and status='active'",
                (user_id, row["course_id"]),
            )
            accepted = c.execute(
                "update learning_plans set status='active', accepted_at=now() "
                "where id=%s returning id::text as id, status, reason, goal, daily_minutes, plan",
                (plan_id,),
            ).fetchone()
        return dict(accepted)


# ==================== placement_repo ====================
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


# ==================== quiz_repo ====================
_QUIZ_COLS = ("id::text, user_id::text, concept_id::text, status, attempts, correct, "
         "kind, start_p")


class QuizRepo:
    def __init__(self, pool) -> None:
        self._pool = pool

    def active_session(self, user_id: str, concept_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(f"select {_QUIZ_COLS} from quiz_sessions where user_id=%s and "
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
                    f"values (%s,%s,%s,%s) returning {_QUIZ_COLS}",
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
