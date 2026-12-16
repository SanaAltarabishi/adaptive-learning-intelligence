import json
from dataclasses import dataclass
from datetime import datetime, timezone

from psycopg.errors import UniqueViolation

from app.core.errors import ConflictError, NotFoundError
from app.learning.difficulty import effective_difficulty
from app.learning.placement import MIN_STAGES_FOR_PLACEMENT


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

    _STAGE_MAP_SQL = """
        with own as (
            select id, title, language, status from courses
            where id = %(cid)s and owner_id = %(uid)s
        )
        select
          (select jsonb_build_object('id', o.id::text, 'title', o.title,
                                     'language', o.language, 'status', o.status)
             from own o) as course,
          coalesce((select jsonb_agg(jsonb_build_object(
                      'id', k.id::text, 'name', k.name, 'description', k.description,
                      'order_index', k.order_index, 'content_status', k.content_status)
                    order by k.order_index, k.name)
                    from concepts k join own o on o.id = k.course_id), '[]'::jsonb) as concepts,
          coalesce((select jsonb_agg(jsonb_build_object(
                      'cid', p.concept_id::text, 'pid', p.prerequisite_id::text))
                    from concept_prerequisites p
                    join concepts k on k.id = p.concept_id
                    join own o on o.id = k.course_id), '[]'::jsonb) as edges,
          coalesce((select jsonb_agg(jsonb_build_object(
                      'cid', m.concept_id::text, 'p_known', m.p_known,
                      'attempts', m.attempts, 'is_mastered', m.mastered_at is not null))
                    from student_mastery m
                    join concepts k on k.id = m.concept_id
                    join own o on o.id = k.course_id
                    where m.user_id = %(uid)s), '[]'::jsonb) as mastery,
          coalesce((select jsonb_agg(jsonb_build_object('cid', t.cid, 'n', t.n))
                    from (select q.concept_id::text as cid, count(*) as n
                          from questions q
                          join concepts k on k.id = q.concept_id
                          join own o on o.id = k.course_id
                          where q.status = 'active' group by q.concept_id) t),
                   '[]'::jsonb) as question_counts,
          coalesce((select jsonb_agg(r.concept_id::text order by r.due_at)
                    from review_state r
                    join concepts k on k.id = r.concept_id
                    join own o on o.id = k.course_id
                    where r.user_id = %(uid)s and r.due_at <= now()), '[]'::jsonb) as due,
          (exists (select 1 from placement_sessions ps join own o on o.id = ps.course_id
                   where ps.user_id = %(uid)s and ps.status = 'active')
           or ((select count(*) from concepts k join own o on o.id = k.course_id) >= {min_stages}
               and not exists (select 1 from placement_sessions ps join own o on o.id = ps.course_id
                               where ps.user_id = %(uid)s)
               and not exists (select 1 from student_mastery m
                               join concepts k on k.id = m.concept_id
                               join own o on o.id = k.course_id
                               where m.user_id = %(uid)s))
          ) as placement_pending
    """.replace("{min_stages}", str(MIN_STAGES_FOR_PLACEMENT))

    def stage_map_bundle(self, user_id: str, course_id: str) -> dict:
        """Everything the stage map needs in ONE round trip (was seven). Every sub-select is
        scoped through the `own` CTE, so a course the user does not own yields nothing."""
        with self._pool.connection() as c:
            row = c.execute(self._STAGE_MAP_SQL, {"cid": course_id, "uid": user_id}).fetchone()
        if not row or not row["course"]:
            raise NotFoundError("Course not found")
        concepts = row["concepts"]
        prereqs: dict[str, list[str]] = {r["id"]: [] for r in concepts}
        for e in row["edges"]:
            prereqs.setdefault(e["cid"], []).append(e["pid"])
        mastery = {m["cid"]: (float(m["p_known"]), int(m["attempts"])) for m in row["mastery"]}
        mastered = {m["cid"] for m in row["mastery"] if m["is_mastered"]}
        return {
            "course": dict(row["course"]),
            "concepts": concepts,
            "prerequisites": prereqs,
            "mastery": mastery,
            "mastered": mastered,
            "question_counts": {r["cid"]: int(r["n"]) for r in row["question_counts"]},
            "due": list(row["due"]),
            "placement_pending": bool(row["placement_pending"]),
        }

    _LESSON_CTX_SQL = """
        with k as (
            select k.id, k.course_id, k.name, k.description
            from concepts k join courses co on co.id = k.course_id
            where k.id = %(kid)s and co.owner_id = %(uid)s
        )
        select
          (select jsonb_build_object('id', k.id::text, 'course_id', k.course_id::text,
                                     'name', k.name, 'description', k.description) from k) as concept,
          coalesce((select jsonb_agg(c.id::text order by c.order_index, c.name)
                    from concepts c join k on c.course_id = k.course_id), '[]'::jsonb) as concept_order,
          coalesce((select jsonb_agg(jsonb_build_object(
                      'cid', p.concept_id::text, 'pid', p.prerequisite_id::text))
                    from concept_prerequisites p
                    join concepts c on c.id = p.concept_id
                    join k on c.course_id = k.course_id), '[]'::jsonb) as edges,
          coalesce((select jsonb_agg(jsonb_build_object(
                      'cid', m.concept_id::text, 'p_known', m.p_known,
                      'attempts', m.attempts, 'is_mastered', m.mastered_at is not null))
                    from student_mastery m
                    join concepts c on c.id = m.concept_id
                    join k on c.course_id = k.course_id
                    where m.user_id = %(uid)s), '[]'::jsonb) as mastery,
          coalesce((select jsonb_agg(jsonb_build_object('cid', t.cid, 'n', t.n))
                    from (select q.concept_id::text as cid, count(*) as n
                          from questions q
                          join concepts c on c.id = q.concept_id
                          join k on c.course_id = k.course_id
                          where q.status = 'active' group by q.concept_id) t),
                   '[]'::jsonb) as question_counts,
          exists (select 1 from review_state r join k on r.concept_id = k.id
                  where r.user_id = %(uid)s and r.due_at <= now()) as due_review,
          coalesce((select jsonb_agg(jsonb_build_object(
                      'mode', l.mode, 'title', l.title, 'content', l.content,
                      'sources', l.sources, 'quality', l.quality))
                    from concept_lessons l join k on l.concept_id = k.id
                    where l.user_id = %(uid)s), '[]'::jsonb) as lessons,
          exists (select 1 from jobs j join k on j.payload->>'concept_id' = k.id::text
                  where j.status in ('queued', 'running')
                    and j.kind in ('generate_concept', 'generate_lesson')) as job_running
    """

    _NEXT_Q_SQL = """
        with s as (
            select * from quiz_sessions where id = %(sid)s and user_id = %(uid)s
        )
        select
          (select jsonb_build_object('id', s.id::text, 'user_id', s.user_id::text,
                    'concept_id', s.concept_id::text, 'status', s.status, 'attempts', s.attempts,
                    'correct', s.correct, 'kind', s.kind, 'start_p', s.start_p, 'stars', s.stars)
             from s) as session,
          coalesce((select jsonb_agg(jsonb_build_object('q', a.question_id::text,
                                                         'correct', a.correct)
                                     order by a.created_at)
                    from attempts a join s on a.session_id = s.id), '[]'::jsonb) as attempts,
          coalesce((select jsonb_agg(to_jsonb(q)) from questions q
                    join s on q.concept_id = s.concept_id where q.status = 'active'),
                   '[]'::jsonb) as questions,
          coalesce((select jsonb_agg(distinct a.question_id::text)
                    from attempts a
                    join questions k on k.id = a.question_id
                    join s on k.concept_id = s.concept_id
                    where a.user_id = %(uid)s), '[]'::jsonb) as seen
    """

    def next_question_context(self, user_id: str, session_id: str) -> dict:
        """Everything needed to pick the next question in ONE round trip (was five)."""
        with self._pool.connection() as c:
            row = c.execute(self._NEXT_Q_SQL, {"sid": session_id, "uid": user_id}).fetchone()
        sess = row["session"] if row else None
        if not sess:
            raise NotFoundError("Quiz session not found")
        if sess["status"] != "active":
            raise ConflictError("Quiz session already finished")
        return {
            "session": sess,
            "asked": {a["q"] for a in row["attempts"]},
            "outcomes": [bool(a["correct"]) for a in row["attempts"]],
            "questions": [self._row(q) for q in row["questions"]],
            "seen": set(row["seen"]),
        }

    def lesson_context_bundle(self, user_id: str, concept_id: str) -> dict:
        """Everything the lesson screen needs in ONE round trip (was eight), ownership-scoped."""
        with self._pool.connection() as c:
            row = c.execute(self._LESSON_CTX_SQL, {"kid": concept_id, "uid": user_id}).fetchone()
        if not row or not row["concept"]:
            raise NotFoundError("Stage not found")
        concept = row["concept"]
        order = row["concept_order"]
        prereqs: dict[str, list[str]] = {cid: [] for cid in order}
        for e in row["edges"]:
            prereqs.setdefault(e["cid"], []).append(e["pid"])
        return {
            "concept": ConceptInfo(
                concept["id"], concept["course_id"], concept["name"], concept["description"]),
            "concept_order": order,
            "prerequisites": prereqs,
            "mastery": {m["cid"]: (float(m["p_known"]), int(m["attempts"])) for m in row["mastery"]},
            "mastered": {m["cid"] for m in row["mastery"] if m["is_mastered"]},
            "question_counts": {r["cid"]: int(r["n"]) for r in row["question_counts"]},
            "due_review": bool(row["due_review"]),
            "lessons_by_mode": {l["mode"]: l for l in row["lessons"]},
            "job_running": bool(row["job_running"]),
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

            rest = c.execute(
                "select "
                "coalesce((select jsonb_agg(question_id::text) from attempts "
                "          where session_id=%(sid)s), '[]'::jsonb) as asked, "
                "coalesce((select jsonb_agg(distinct a.question_id::text) from attempts a "
                "          join questions k on k.id=a.question_id "
                "          where a.user_id=%(uid)s and k.concept_id=%(cid)s), '[]'::jsonb) as seen, "
                "(select p_known from student_mastery "
                " where user_id=%(uid)s and concept_id=%(cid)s) as prior, "
                "(select count(*) from questions "
                " where concept_id=%(cid)s and status='active') as active_count, "
                "(select jsonb_build_object('easiness', easiness, 'interval_days', interval_days, "
                "        'repetitions', repetitions) from review_state "
                " where user_id=%(uid)s and concept_id=%(cid)s) as review",
                {"sid": session_id, "uid": user_id, "cid": q.concept_id},
            ).fetchone()
        rev = rest["review"]

        return {
            "session": dict(sess),
            "question": q,
            "asked": set(rest["asked"]),
            "seen": set(rest["seen"]),
            "prior": float(rest["prior"]) if rest["prior"] is not None else None,
            "active_count": int(rest["active_count"]),
            "review": (
                (float(rev["easiness"]), int(rev["interval_days"]), int(rev["repetitions"]))
                if rev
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


    def placement_estimate(self, user_id: str, concept_id: str) -> tuple[float, float] | None:
        """(score, p_init) the student's finished level test gave THIS concept, None if none."""
        with self._pool.connection() as c:
            r = c.execute(
                "select score, p_init from placement_concept_results "
                "where user_id=%s and concept_id=%s",
                (user_id, concept_id),
            ).fetchone()
        return (float(r["score"]), float(r["p_init"])) if r else None

    def questions_by_ids(self, question_ids: list[str]) -> list[QuestionRow]:
        """Active questions among the ids, in ONE query (a quarantined one is simply missing)."""
        if not question_ids:
            return []
        with self._pool.connection() as c:
            rows = c.execute(
                "select * from questions where id = any(%s::uuid[]) and status='active'",
                (question_ids,),
            ).fetchall()
        return [self._row(r) for r in rows]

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


    def get_lesson(self, user_id: str, concept_id: str, mode: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select title, mode, content, sources, quality from concept_lessons "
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
        quality: str = "structured",
    ) -> None:
        with self._pool.connection() as c:
            c.execute(
                "insert into concept_lessons (user_id, concept_id, mode, title, content, sources, "
                "quality) values (%s,%s,%s,%s,%s,%s::jsonb,%s) "
                "on conflict (user_id, concept_id, mode) do update set "
                "title=excluded.title, content=excluded.content, sources=excluded.sources, "
                "quality=excluded.quality",
                (user_id, concept_id, mode, title, content, json.dumps(sources), quality),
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


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
