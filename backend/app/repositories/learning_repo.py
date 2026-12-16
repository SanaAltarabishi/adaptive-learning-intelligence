import json
from dataclasses import dataclass
from datetime import datetime, timezone

from psycopg.errors import UniqueViolation

from app.core.errors import ConflictError, NotFoundError
from app.learning.difficulty import effective_difficulty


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

    def stage_map_bundle(self, user_id: str, course_id: str) -> dict:
        with self._pool.connection() as c:
            course = c.execute(
                "select id::text as id, title, language, status "
                "from courses where id=%s and owner_id=%s",
                (course_id, user_id),
            ).fetchone()
            if not course:
                raise NotFoundError("Course not found")

            concepts = c.execute(
                "select id::text as id, name, description, order_index, content_status "
                "from concepts where course_id=%s order by order_index, name",
                (course_id,),
            ).fetchall()

            edges = c.execute(
                "select p.concept_id::text as cid, p.prerequisite_id::text as pid "
                "from concept_prerequisites p join concepts k on k.id = p.concept_id "
                "where k.course_id=%s",
                (course_id,),
            ).fetchall()

            mastery_rows = c.execute(
                "select m.concept_id::text as cid, m.p_known, m.attempts, "
                "(m.mastered_at is not null) as is_mastered "
                "from student_mastery m join concepts k on k.id = m.concept_id "
                "where m.user_id=%s and k.course_id=%s",
                (user_id, course_id),
            ).fetchall()

            count_rows = c.execute(
                "select q.concept_id::text as cid, count(*) as n "
                "from questions q join concepts k on k.id=q.concept_id "
                "where k.course_id=%s and q.status='active' group by q.concept_id",
                (course_id,),
            ).fetchall()

            due_rows = c.execute(
                "select r.concept_id::text as cid from review_state r "
                "join concepts k on k.id=r.concept_id "
                "where r.user_id=%s and k.course_id=%s and r.due_at <= now() order by r.due_at",
                (user_id, course_id),
            ).fetchall()

            active_placement = (
                c.execute(
                    "select 1 from placement_sessions where user_id=%s and course_id=%s "
                    "and status='active' limit 1",
                    (user_id, course_id),
                ).fetchone()
                is not None
            )

        prereqs: dict[str, list[str]] = {r["id"]: [] for r in concepts}
        for e in edges:
            prereqs.setdefault(e["cid"], []).append(e["pid"])

        mastery: dict[str, tuple[float, int]] = {}
        mastered: set[str] = set()
        for m in mastery_rows:
            mastery[m["cid"]] = (float(m["p_known"]), int(m["attempts"]))
            if m["is_mastered"]:
                mastered.add(m["cid"])

        return {
            "course": dict(course),
            "concepts": [dict(r) for r in concepts],
            "prerequisites": prereqs,
            "mastery": mastery,
            "mastered": mastered,
            "question_counts": {r["cid"]: int(r["n"]) for r in count_rows},
            "due": [r["cid"] for r in due_rows],
            "has_active_placement": active_placement,
        }

    def lesson_context_bundle(self, user_id: str, concept_id: str) -> dict:
        with self._pool.connection() as c:
            concept = c.execute(
                "select k.id::text as id, k.course_id::text as course_id, k.name, k.description "
                "from concepts k join courses co on co.id=k.course_id "
                "where k.id=%s and co.owner_id=%s",
                (concept_id, user_id),
            ).fetchone()
            if not concept:
                raise NotFoundError("Stage not found")
            course_id = concept["course_id"]

            concepts = c.execute(
                "select id::text as id from concepts where course_id=%s order by order_index, name",
                (course_id,),
            ).fetchall()
            edges = c.execute(
                "select p.concept_id::text as cid, p.prerequisite_id::text as pid "
                "from concept_prerequisites p join concepts k on k.id = p.concept_id "
                "where k.course_id=%s",
                (course_id,),
            ).fetchall()
            mastery_rows = c.execute(
                "select m.concept_id::text as cid, m.p_known, m.attempts, "
                "(m.mastered_at is not null) as is_mastered "
                "from student_mastery m join concepts k on k.id = m.concept_id "
                "where m.user_id=%s and k.course_id=%s",
                (user_id, course_id),
            ).fetchall()
            count_rows = c.execute(
                "select q.concept_id::text as cid, count(*) as n "
                "from questions q join concepts k on k.id=q.concept_id "
                "where k.course_id=%s and q.status='active' group by q.concept_id",
                (course_id,),
            ).fetchall()
            due_row = c.execute(
                "select 1 from review_state where user_id=%s and concept_id=%s and due_at <= now()",
                (user_id, concept_id),
            ).fetchone()
            lessons = c.execute(
                "select mode, title, content, sources from concept_lessons "
                "where user_id=%s and concept_id=%s",
                (user_id, concept_id),
            ).fetchall()
            job_running = (
                c.execute(
                    "select 1 from jobs where status in ('queued','running') "
                    "and kind='generate_concept' and payload->>'concept_id'=%s limit 1",
                    (concept_id,),
                ).fetchone()
                is not None
            )

        prereqs: dict[str, list[str]] = {r["id"]: [] for r in concepts}
        for e in edges:
            prereqs.setdefault(e["cid"], []).append(e["pid"])
        mastery: dict[str, tuple[float, int]] = {}
        mastered: set[str] = set()
        for m in mastery_rows:
            mastery[m["cid"]] = (float(m["p_known"]), int(m["attempts"]))
            if m["is_mastered"]:
                mastered.add(m["cid"])

        return {
            "concept": ConceptInfo(
                concept["id"], course_id, concept["name"], concept["description"]
            ),
            "concept_order": [r["id"] for r in concepts],
            "prerequisites": prereqs,
            "mastery": mastery,
            "mastered": mastered,
            "question_counts": {r["cid"]: int(r["n"]) for r in count_rows},
            "due_review": due_row is not None,
            "lessons_by_mode": {row["mode"]: dict(row) for row in lessons},
            "job_running": job_running,
        }

    def profile_bundle(self, user_id: str, course_id: str, limit: int = 50) -> dict:
        with self._pool.connection() as c:
            concepts = c.execute(
                "select id::text as id, name, description, order_index, content_status "
                "from concepts where course_id=%s order by order_index, name",
                (course_id,),
            ).fetchall()
            mastery_rows = c.execute(
                "select m.concept_id::text as cid, m.p_known, m.attempts, "
                "(m.mastered_at is not null) as is_mastered "
                "from student_mastery m join concepts k on k.id = m.concept_id "
                "where m.user_id=%s and k.course_id=%s",
                (user_id, course_id),
            ).fetchall()
            history = c.execute(
                "select a.id::text as id, k.id::text as concept_id, k.name as concept_name, "
                "q.difficulty, a.selected_index, q.correct_index, a.correct, "
                "a.p_before, a.p_after, a.created_at "
                "from attempts a "
                "join questions q on q.id = a.question_id "
                "join concepts k on k.id = q.concept_id "
                "where a.user_id=%s and k.course_id=%s "
                "order by a.created_at desc limit %s",
                (user_id, course_id, limit),
            ).fetchall()

        mastery: dict[str, tuple[float, int]] = {}
        mastered: set[str] = set()
        for m in mastery_rows:
            mastery[m["cid"]] = (float(m["p_known"]), int(m["attempts"]))
            if m["is_mastered"]:
                mastered.add(m["cid"])

        return {
            "concepts": [dict(r) for r in concepts],
            "mastery": mastery,
            "mastered": mastered,
            "history": [dict(r) for r in history],
        }

    def answer_context(self, user_id: str, session_id: str, question_id: str) -> dict:
        with self._pool.connection() as c:
            sess = c.execute(
                "select id::text, user_id::text, concept_id::text, status, attempts, "
                "correct, kind, start_p from quiz_sessions where id=%s",
                (session_id,),
            ).fetchone()
            if not sess or str(sess["user_id"]) != user_id:
                raise NotFoundError("Quiz session not found")
            if sess["status"] != "active":
                raise ConflictError("Quiz session already finished")

            q_row = c.execute(
                "select * from questions where id=%s and status='active'",
                (question_id,),
            ).fetchone()
            if not q_row:
                raise NotFoundError("Question not found")
            q = self._row(q_row)

            asked_rows = c.execute(
                "select question_id::text as q from attempts where session_id=%s",
                (session_id,),
            ).fetchall()
            seen_rows = c.execute(
                "select distinct a.question_id::text as q from attempts a "
                "join questions k on k.id=a.question_id "
                "where a.user_id=%s and k.concept_id=%s",
                (user_id, q.concept_id),
            ).fetchall()
            mastery_row = c.execute(
                "select p_known from student_mastery where user_id=%s and concept_id=%s",
                (user_id, q.concept_id),
            ).fetchone()
            active_cnt = int(
                c.execute(
                    "select count(*) as n from questions where concept_id=%s and status='active'",
                    (q.concept_id,),
                ).fetchone()["n"]
            )
            rev_row = c.execute(
                "select easiness, interval_days, repetitions from review_state "
                "where user_id=%s and concept_id=%s",
                (user_id, q.concept_id),
            ).fetchone()

        return {
            "session": dict(sess),
            "question": q,
            "asked": {r["q"] for r in asked_rows},
            "seen": {r["q"] for r in seen_rows},
            "prior": float(mastery_row["p_known"]) if mastery_row else None,
            "active_count": active_cnt,
            "review": (
                (
                    float(rev_row["easiness"]),
                    int(rev_row["interval_days"]),
                    int(rev_row["repetitions"]),
                )
                if rev_row
                else None
            ),
        }

    def finalize_quiz(
        self,
        user_id: str,
        concept_id: str,
        session_id: str,
        status: str,
        stars: int,
        mark_mastered: bool,
        easiness: float,
        interval: int,
        reps: int,
        due_at: datetime,
    ) -> None:
        with self._pool.connection() as c, c.transaction():
            c.execute(
                "update quiz_sessions set status=%s, stars=%s, ended_at=now() where id=%s",
                (status, stars, session_id),
            )
            if mark_mastered:
                c.execute(
                    "update student_mastery set mastered_at = coalesce(mastered_at, now()) "
                    "where user_id=%s and concept_id=%s",
                    (user_id, concept_id),
                )
            c.execute(
                "insert into review_state (user_id, concept_id, easiness, interval_days, "
                "repetitions, due_at) values (%s,%s,%s,%s,%s,%s) "
                "on conflict (user_id, concept_id) do update set easiness=excluded.easiness, "
                "interval_days=excluded.interval_days, repetitions=excluded.repetitions, "
                "due_at=excluded.due_at",
                (user_id, concept_id, easiness, interval, reps, due_at),
            )

    def course_info(self, user_id: str, course_id: str) -> dict:
        with self._pool.connection() as c:
            r = c.execute(
                "select id::text as id, title, language, status "
                "from courses where id=%s and owner_id=%s",
                (course_id, user_id),
            ).fetchone()
        if not r:
            raise NotFoundError("Course not found")
        return dict(r)

    def concept_info(self, concept_id: str) -> ConceptInfo:
        with self._pool.connection() as c:
            r = c.execute(
                "select id::text, course_id::text, name, description "
                "from concepts where id=%s",
                (concept_id,),
            ).fetchone()
        if not r:
            raise NotFoundError("Stage not found")
        return ConceptInfo(r["id"], r["course_id"], r["name"], r["description"])

    def concepts(self, course_id: str) -> list[dict]:
        with self._pool.connection() as c:
            return c.execute(
                "select id::text as id, name, description, order_index, content_status from concepts "
                "where course_id=%s order by order_index, name",
                (course_id,),
            ).fetchall()

    def prerequisites(self, course_id: str) -> dict[str, list[str]]:
        with self._pool.connection() as c:
            concepts = c.execute(
                "select id from concepts where course_id=%s", (course_id,)
            ).fetchall()
            edges = c.execute(
                "select p.concept_id, p.prerequisite_id from concept_prerequisites p "
                "join concepts k on k.id = p.concept_id where k.course_id=%s",
                (course_id,),
            ).fetchall()
        graph: dict[str, list[str]] = {str(r["id"]): [] for r in concepts}
        for e in edges:
            graph[str(e["concept_id"])].append(str(e["prerequisite_id"]))
        return graph

    def active_question_counts(self, course_id: str) -> dict[str, int]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select q.concept_id::text as cid, count(*) as n from questions q "
                "join concepts k on k.id=q.concept_id where k.course_id=%s and q.status='active' "
                "group by q.concept_id",
                (course_id,),
            ).fetchall()
        return {r["cid"]: int(r["n"]) for r in rows}

    def list_courses(self, owner_id: str) -> list[dict]:
        with self._pool.connection() as c:
            return c.execute(
                "select co.id::text as id, co.title, co.language, co.status, "
                "(select count(*) from documents d where d.course_id=co.id)::int as documents "
                "from courses co where co.owner_id=%s order by co.created_at desc",
                (owner_id,),
            ).fetchall()

    def count_courses(self, owner_id: str) -> int:
        with self._pool.connection() as c:
            r = c.execute(
                "select count(*) as n from courses where owner_id=%s", (owner_id,)
            ).fetchone()
        return int(r["n"])

    def create_course(self, owner_id: str, title: str, language: str) -> str:
        with self._pool.connection() as c:
            r = c.execute(
                "insert into courses (owner_id, title, language) values (%s,%s,%s) returning id",
                (owner_id, title, language),
            ).fetchone()
        return str(r["id"])

    def delete_course(self, course_id: str) -> None:
        with self._pool.connection() as c:
            c.execute("delete from courses where id=%s", (course_id,))

    def owns_course(self, user_id: str, course_id: str) -> bool:
        with self._pool.connection() as c:
            return (
                c.execute(
                    "select 1 from courses where id=%s and owner_id=%s",
                    (course_id, user_id),
                ).fetchone()
                is not None
            )

    def mastery(self, user_id: str, course_id: str) -> dict[str, tuple[float, int]]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select m.concept_id, m.p_known, m.attempts from student_mastery m "
                "join concepts k on k.id = m.concept_id where m.user_id=%s and k.course_id=%s",
                (user_id, course_id),
            ).fetchall()
        return {
            str(r["concept_id"]): (float(r["p_known"]), int(r["attempts"]))
            for r in rows
        }

    def mastered_ids(self, user_id: str, course_id: str) -> set[str]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select m.concept_id from student_mastery m join concepts k on k.id = m.concept_id "
                "where m.user_id=%s and k.course_id=%s and m.mastered_at is not null",
                (user_id, course_id),
            ).fetchall()
        return {str(r["concept_id"]) for r in rows}

    def mark_mastered(self, user_id: str, concept_id: str) -> None:
        with self._pool.connection() as c:
            c.execute(
                "update student_mastery set mastered_at = coalesce(mastered_at, now()) "
                "where user_id=%s and concept_id=%s",
                (user_id, concept_id),
            )

    def seen_question_ids(self, user_id: str, concept_id: str) -> set[str]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select distinct a.question_id::text as q from attempts a "
                "join questions k on k.id=a.question_id "
                "where a.user_id=%s and k.concept_id=%s",
                (user_id, concept_id),
            ).fetchall()
        return {r["q"] for r in rows}

    def apply_placement(
        self, user_id: str, priors: dict[str, float], placed_out: set[str]
    ) -> None:
        with self._pool.connection() as c:
            with c.transaction():
                for cid, p in priors.items():
                    if cid in placed_out:
                        c.execute(
                            "insert into student_mastery (user_id, concept_id, p_known, attempts,"
                            " updated_at, mastered_at, placed_out) values (%s,%s,%s,0,now(),now(),true)"
                            " on conflict (user_id, concept_id) do update set p_known=excluded.p_known,"
                            " mastered_at=coalesce(student_mastery.mastered_at, now()),"
                            " placed_out=true, updated_at=now() where student_mastery.attempts=0",
                            (user_id, cid, p),
                        )
                        c.execute(
                            "insert into review_state (user_id, concept_id, easiness, interval_days,"
                            " repetitions, due_at) values (%s,%s,2.5,7,1, now() + interval '7 days')"
                            " on conflict (user_id, concept_id) do nothing",
                            (user_id, cid),
                        )
                    else:
                        c.execute(
                            "insert into student_mastery (user_id, concept_id, p_known, attempts,"
                            " updated_at) values (%s,%s,%s,0,now()) on conflict (user_id, concept_id)"
                            " do update set p_known=excluded.p_known, updated_at=now()"
                            " where student_mastery.attempts=0",
                            (user_id, cid, p),
                        )

    def has_progress(self, user_id: str, course_id: str) -> bool:
        with self._pool.connection() as c:
            return (
                c.execute(
                    "select 1 from student_mastery m join concepts k on k.id=m.concept_id "
                    "where m.user_id=%s and k.course_id=%s and m.attempts>0 limit 1",
                    (user_id, course_id),
                ).fetchone()
                is not None
            )

    def get_mastery(self, user_id: str, concept_id: str) -> float | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select p_known from student_mastery where user_id=%s and concept_id=%s",
                (user_id, concept_id),
            ).fetchone()
        return float(r["p_known"]) if r else None

    def get_review(
        self, user_id: str, concept_id: str
    ) -> tuple[float, int, int] | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select easiness, interval_days, repetitions from review_state "
                "where user_id=%s and concept_id=%s",
                (user_id, concept_id),
            ).fetchone()
        return (
            (float(r["easiness"]), int(r["interval_days"]), int(r["repetitions"]))
            if r
            else None
        )

    def due_concepts(self, user_id: str, course_id: str) -> list[str]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select r.concept_id from review_state r join concepts k on k.id=r.concept_id "
                "where r.user_id=%s and k.course_id=%s and r.due_at <= now() order by r.due_at",
                (user_id, course_id),
            ).fetchall()
        return [str(r["concept_id"]) for r in rows]

    def recent_mistakes(
        self, user_id: str, concept_id: str, limit: int = 5
    ) -> list[str]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select q.stem from attempts a join questions q on q.id=a.question_id "
                "where a.user_id=%s and q.concept_id=%s and not a.correct "
                "order by a.created_at desc limit %s",
                (user_id, concept_id, limit),
            ).fetchall()
        return [r["stem"] for r in rows]

    def attempt_history(
        self, user_id: str, course_id: str, limit: int = 50
    ) -> list[dict]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select a.id::text as id, k.id::text as concept_id, k.name as concept_name, "
                "q.difficulty, a.selected_index, q.correct_index, a.correct, "
                "a.p_before, a.p_after, a.created_at "
                "from attempts a "
                "join questions q on q.id = a.question_id "
                "join concepts k on k.id = q.concept_id "
                "where a.user_id=%s and k.course_id=%s "
                "order by a.created_at desc limit %s",
                (user_id, course_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def record_attempt(
        self,
        user_id: str,
        q: QuestionRow,
        session_id: str,
        selected: int,
        correct: bool,
        new_p: float,
        p_before: float | None = None,
        max_attempts: int | None = None,
    ) -> None:
        try:
            with self._pool.connection() as c:
                with c.transaction():
                    sess = c.execute(
                        "select attempts, status from quiz_sessions where id=%s for update",
                        (session_id,),
                    ).fetchone()
                    if not sess or sess["status"] != "active":
                        raise ConflictError("Quiz session already finished")
                    if (
                        max_attempts is not None
                        and int(sess["attempts"]) >= max_attempts
                    ):
                        raise ConflictError("Quiz session reached maximum attempts")
                    c.execute(
                        "insert into attempts (user_id, question_id, session_id, "
                        "selected_index, correct, p_before, p_after) values (%s,%s,%s,%s,%s,%s,%s)",
                        (user_id, q.id, session_id, selected, correct, p_before, new_p),
                    )
                    c.execute(
                        "update quiz_sessions set attempts=attempts+1, "
                        "correct=correct+%s where id=%s",
                        (1 if correct else 0, session_id),
                    )
                    c.execute(
                        "update questions set attempts_count=attempts_count+1, "
                        "correct_count=correct_count+%s where id=%s",
                        (1 if correct else 0, q.id),
                    )
                    c.execute(
                        "insert into student_mastery (user_id, concept_id, p_known, attempts, "
                        "updated_at) values (%s,%s,%s,1,now()) on conflict (user_id, concept_id) "
                        "do update set p_known=excluded.p_known, "
                        "attempts=student_mastery.attempts+1, updated_at=now()",
                        (user_id, q.concept_id, new_p),
                    )
        except UniqueViolation as exc:
            raise ConflictError("Question already answered in this session") from exc

    def save_review(
        self,
        user_id: str,
        concept_id: str,
        easiness: float,
        interval: int,
        reps: int,
        due_at: datetime,
    ) -> None:
        with self._pool.connection() as c:
            c.execute(
                "insert into review_state (user_id, concept_id, easiness, interval_days, "
                "repetitions, due_at) values (%s,%s,%s,%s,%s,%s) "
                "on conflict (user_id, concept_id) do update set easiness=excluded.easiness, "
                "interval_days=excluded.interval_days, repetitions=excluded.repetitions, "
                "due_at=excluded.due_at",
                (user_id, concept_id, easiness, interval, reps, due_at),
            )

    def get_lesson(self, user_id: str, concept_id: str, mode: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select title, mode, content, sources from concept_lessons "
                "where user_id=%s and concept_id=%s and mode=%s",
                (user_id, concept_id, mode),
            ).fetchone()
        return dict(r) if r else None

    def save_lesson(
        self,
        user_id: str,
        concept_id: str,
        mode: str,
        title: str,
        content: str,
        sources: list[dict],
    ) -> None:
        with self._pool.connection() as c:
            c.execute(
                "insert into concept_lessons (user_id, concept_id, mode, title, content, sources) "
                "values (%s,%s,%s,%s,%s,%s::jsonb) "
                "on conflict (user_id, concept_id, mode) do update set "
                "title=excluded.title, content=excluded.content, sources=excluded.sources",
                (user_id, concept_id, mode, title, content, json.dumps(sources)),
            )

    @staticmethod
    def _row(r) -> QuestionRow:
        return QuestionRow(
            str(r["id"]),
            str(r["concept_id"]),
            r["stem"],
            list(r["options"]),
            int(r["correct_index"]),
            effective_difficulty(
                float(r["difficulty"]),
                int(r.get("attempts_count") or 0),
                int(r.get("correct_count") or 0),
            ),
            r["explanation"],
        )

    def get_question(self, question_id: str) -> QuestionRow:
        with self._pool.connection() as c:
            r = c.execute(
                "select * from questions where id=%s and status='active'",
                (question_id,),
            ).fetchone()
        if not r:
            raise NotFoundError("Question not found")
        return self._row(r)

    def get_question_for_chat(self, question_id: str, concept_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select stem, options, correct_index, explanation from questions "
                "where id=%s and concept_id=%s",
                (question_id, concept_id),
            ).fetchone()
        if not r:
            return None
        return {
            "stem": r["stem"],
            "options": list(r["options"]),
            "correct_index": int(r["correct_index"]),
            "explanation": r["explanation"] or "",
        }

    def questions_for_concept(self, concept_id: str) -> list[QuestionRow]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select * from questions where concept_id=%s and status='active'",
                (concept_id,),
            ).fetchall()
        return [self._row(r) for r in rows]

    def active_question_count(self, concept_id: str) -> int:
        with self._pool.connection() as c:
            r = c.execute(
                "select count(*) as n from questions where concept_id=%s and status='active'",
                (concept_id,),
            ).fetchone()
        return int(r["n"])


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


