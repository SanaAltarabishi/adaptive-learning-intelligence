from dataclasses import dataclass
from datetime import datetime, timezone

from app.core.errors import NotFoundError


@dataclass
class QuestionRow:
    id: str
    concept_id: str
    stem: str
    options: list[str]
    correct_index: int
    difficulty: float
    explanation: str | None


@dataclass
class ConceptInfo:
    id: str
    course_id: str
    name: str
    description: str | None


class LearningRepo:
    """Student-facing reads/writes. Only 'active' (auto-verified) questions are ever served."""

    def __init__(self, pool) -> None:
        self._pool = pool

    # --- concepts / graph
    def concept_info(self, concept_id: str) -> ConceptInfo:
        with self._pool.connection() as c:
            r = c.execute("select id::text, course_id::text, name, description "
                          "from concepts where id=%s", (concept_id,)).fetchone()
        if not r:
            raise NotFoundError("Stage not found")
        return ConceptInfo(r["id"], r["course_id"], r["name"], r["description"])

    def concepts(self, course_id: str) -> list[dict]:
        with self._pool.connection() as c:
            return c.execute("select id::text as id, name, description, order_index, content_status from concepts "
                             "where course_id=%s order by order_index, name", (course_id,)).fetchall()

    def prerequisites(self, course_id: str) -> dict[str, list[str]]:
        with self._pool.connection() as c:
            concepts = c.execute("select id from concepts where course_id=%s", (course_id,)).fetchall()
            edges = c.execute(
                "select p.concept_id, p.prerequisite_id from concept_prerequisites p "
                "join concepts k on k.id = p.concept_id where k.course_id=%s", (course_id,)).fetchall()
        graph: dict[str, list[str]] = {str(r["id"]): [] for r in concepts}
        for e in edges:
            graph[str(e["concept_id"])].append(str(e["prerequisite_id"]))
        return graph

    def active_question_counts(self, course_id: str) -> dict[str, int]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select q.concept_id::text as cid, count(*) as n from questions q "
                "join concepts k on k.id=q.concept_id where k.course_id=%s and q.status='active' "
                "group by q.concept_id", (course_id,)).fetchall()
        return {r["cid"]: int(r["n"]) for r in rows}

    def list_courses(self) -> list[dict]:
        with self._pool.connection() as c:
            return c.execute("select id::text as id, title, language, status from courses "
                             "order by title").fetchall()

    def create_course(self, title: str, language: str) -> str:
        with self._pool.connection() as c:
            r = c.execute("insert into courses (title, language) values (%s,%s) returning id",
                          (title, language)).fetchone()
        return str(r["id"])

    # --- mastery / review
    def mastery(self, user_id: str, course_id: str) -> dict[str, tuple[float, int]]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select m.concept_id, m.p_known, m.attempts from student_mastery m "
                "join concepts k on k.id = m.concept_id where m.user_id=%s and k.course_id=%s",
                (user_id, course_id)).fetchall()
        return {str(r["concept_id"]): (float(r["p_known"]), int(r["attempts"])) for r in rows}

    def get_mastery(self, user_id: str, concept_id: str) -> float | None:
        with self._pool.connection() as c:
            r = c.execute("select p_known from student_mastery where user_id=%s and concept_id=%s",
                          (user_id, concept_id)).fetchone()
        return float(r["p_known"]) if r else None

    def get_review(self, user_id: str, concept_id: str) -> tuple[float, int, int] | None:
        with self._pool.connection() as c:
            r = c.execute("select easiness, interval_days, repetitions from review_state "
                          "where user_id=%s and concept_id=%s", (user_id, concept_id)).fetchone()
        return (float(r["easiness"]), int(r["interval_days"]), int(r["repetitions"])) if r else None

    def due_concepts(self, user_id: str, course_id: str) -> list[str]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select r.concept_id from review_state r join concepts k on k.id=r.concept_id "
                "where r.user_id=%s and k.course_id=%s and r.due_at <= now() order by r.due_at",
                (user_id, course_id)).fetchall()
        return [str(r["concept_id"]) for r in rows]

    def recent_mistakes(self, user_id: str, concept_id: str, limit: int = 5) -> list[str]:
        """Question stems only. Correct answers are never exposed outside the quiz flow."""
        with self._pool.connection() as c:
            rows = c.execute(
                "select q.stem from attempts a join questions q on q.id=a.question_id "
                "where a.user_id=%s and q.concept_id=%s and not a.correct "
                "order by a.created_at desc limit %s", (user_id, concept_id, limit)).fetchall()
        return [r["stem"] for r in rows]

    def record_attempt(self, user_id: str, q: QuestionRow, session_id: str, selected: int,
                       correct: bool, new_p: float, easiness: float, interval: int, reps: int,
                       due_at: datetime) -> None:
        """One transaction keeps attempt, mastery, review state, session and stats consistent."""
        with self._pool.connection() as c:
            with c.transaction():
                c.execute("insert into attempts (user_id, question_id, session_id, selected_index, "
                          "correct) values (%s,%s,%s,%s,%s)",
                          (user_id, q.id, session_id, selected, correct))
                c.execute("update quiz_sessions set attempts=attempts+1, "
                          "correct=correct+%s where id=%s", (1 if correct else 0, session_id))
                c.execute("update questions set attempts_count=attempts_count+1, "
                          "correct_count=correct_count+%s where id=%s",
                          (1 if correct else 0, q.id))
                c.execute(
                    "insert into student_mastery (user_id, concept_id, p_known, attempts, updated_at)"
                    " values (%s,%s,%s,1,now()) on conflict (user_id, concept_id) do update set "
                    "p_known=excluded.p_known, attempts=student_mastery.attempts+1, updated_at=now()",
                    (user_id, q.concept_id, new_p))
                c.execute(
                    "insert into review_state (user_id, concept_id, easiness, interval_days, "
                    "repetitions, due_at) values (%s,%s,%s,%s,%s,%s) "
                    "on conflict (user_id, concept_id) do update set easiness=excluded.easiness, "
                    "interval_days=excluded.interval_days, repetitions=excluded.repetitions, "
                    "due_at=excluded.due_at",
                    (user_id, q.concept_id, easiness, interval, reps, due_at))

    # --- questions
    @staticmethod
    def _row(r) -> QuestionRow:
        return QuestionRow(str(r["id"]), str(r["concept_id"]), r["stem"], list(r["options"]),
                           int(r["correct_index"]), float(r["difficulty"]), r["explanation"])

    def get_question(self, question_id: str) -> QuestionRow:
        with self._pool.connection() as c:
            r = c.execute("select * from questions where id=%s and status='active'",
                          (question_id,)).fetchone()
        if not r:
            raise NotFoundError("Question not found")
        return self._row(r)

    def questions_for_concept(self, concept_id: str) -> list[QuestionRow]:
        with self._pool.connection() as c:
            rows = c.execute("select * from questions where concept_id=%s and status='active'",
                             (concept_id,)).fetchall()
        return [self._row(r) for r in rows]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


