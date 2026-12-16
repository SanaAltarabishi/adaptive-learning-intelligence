import json
from types import SimpleNamespace
from typing import Mapping
from pgvector import Vector

from app.learning.placement import (
    QUESTIONS_PER_CONCEPT,
    ConceptSupply,
    decide_readiness,
    pick_questions,
    question_problems,
)


class ContentRepo:
    """Persistence for the automatic content pipeline, reports and course status."""

    def __init__(self, pool) -> None:
        self._pool = pool

    def set_course_status(
        self, course_id: str, status: str, detail: str | None
    ) -> None:
        with self._pool.connection() as c:
            c.execute(
                "update courses set status=%s, status_detail=%s where id=%s",
                (status, detail, course_id),
            )

    def count_processing(self, owner_id: str) -> int:
        with self._pool.connection() as c:
            r = c.execute(
                "select count(*) as n from courses where owner_id=%s and status='processing'",
                (owner_id,),
            ).fetchone()
        return int(r["n"])

    def course_status(self, course_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select co.id::text, co.title, co.status, co.status_detail, "
                "(select count(*) from concepts k where k.course_id=co.id) as concepts, "
                "(select count(*) from questions q join concepts k on k.id=q.concept_id "
                " where k.course_id=co.id and q.status='active') as active_questions, "
                "(select count(*) from questions q join concepts k on k.id=q.concept_id "
                " where k.course_id=co.id and q.status='rejected') as rejected_questions, "
                "(select count(*) from concepts k where k.course_id=co.id "
                " and k.content_status='ready') as ready_concepts, "
                "(select count(*) from concepts k where k.course_id=co.id "
                " and k.content_status in ('queued','generating')) as generating_concepts, "
                "(select count(*) from concepts k where k.course_id=co.id "
                " and k.content_status='failed') as failed_concepts, "
                "(select count(*) from concepts k where k.course_id=co.id and "
                " (select count(*) from questions q where q.concept_id=k.id "
                "  and q.status='active') >= 2) as probe_ready_concepts, "
                "(select jsonb_build_object('id', j.id::text, 'status', j.status, "
                " 'attempts', j.attempts, 'last_error', j.last_error) from jobs j "
                " where j.kind='process_course' and j.payload->>'course_id' = co.id::text "
                " order by j.created_at desc limit 1) as job "
                "from courses co where co.id=%s",
                (course_id,),
            ).fetchone()
        return dict(r) if r else None


    def course_outline_items(self, course_id: str) -> list[tuple[list[str], str]]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select heading_path, content from document_chunks "
                "where course_id=%s order by document_id, chunk_index",
                (course_id,),
            ).fetchall()
        return [(list(r["heading_path"] or []), r["content"]) for r in rows]

    def chunk_embeddings(self, course_id: str) -> dict[str, list[float]]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select id::text as id, embedding from document_chunks "
                "where course_id=%s",
                (course_id,),
            ).fetchall()
        return {
            r["id"]: (
                [float(x) for x in r["embedding"].to_list()]
                if isinstance(r["embedding"], Vector)
                else [float(x) for x in r["embedding"]]
            )
            for r in rows
        }

    def assign_chunk_concepts(self, mapping: Mapping[str, str]) -> None:
        if not mapping:
            return
        with self._pool.connection() as c:
            with c.transaction():
                with c.cursor() as cur:
                    cur.executemany(
                        "update document_chunks set concept_id=%s where id=%s",
                        [(cid, chunk) for chunk, cid in mapping.items()],
                    )

    def concept_chunks(self, concept_id: str, limit: int = 40) -> list[tuple[str, str]]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select id::text as id, content from document_chunks "
                "where concept_id=%s and content_type in ('text','code','table') "
                "order by chunk_index limit %s",
                (concept_id, limit),
            ).fetchall()
        return [(r["id"], r["content"]) for r in rows]

    def concept_chunks_rich(self, concept_id: str, limit: int = 6) -> list[dict]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select id::text as id, document_id::text as document_id, content, "
                "content_type, heading_path, page "
                "from document_chunks "
                "where concept_id=%s and content_type in ('text','code','table') "
                "order by chunk_index limit %s",
                (concept_id, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def placement_level_for_concept(self, concept_id: str) -> float | None:
        """The course owner's level-test score (0..1) on THIS concept, None if not taken/skipped."""
        with self._pool.connection() as c:
            r = c.execute(
                "select r.score from placement_concept_results r "
                "join concepts k on k.id = r.concept_id "
                "join courses co on co.id = k.course_id and co.owner_id = r.user_id "
                "where k.id=%s", (concept_id,),
            ).fetchone()
        return float(r["score"]) if r else None

    def concept_with_owner(self, concept_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select k.id::text as id, k.course_id::text as course_id, "
                "k.name, k.description, co.owner_id::text as owner_id "
                "from concepts k join courses co on co.id=k.course_id where k.id=%s",
                (concept_id,),
            ).fetchone()
        return dict(r) if r else None

    def set_concept_status(
        self, concept_id: str, status: str, error: str | None = None
    ) -> None:
        with self._pool.connection() as c:
            c.execute(
                "update concepts set content_status=%s, content_error=%s, "
                "generated_at = case when %s='ready' then now() else generated_at end "
                "where id=%s",
                (status, error, status, concept_id),
            )

    def set_concepts_queued(self, concept_ids: list[str]) -> None:
        if not concept_ids:
            return
        with self._pool.connection() as c:
            c.execute(
                "update concepts set content_status='queued', content_error=null "
                "where id = any(%s::uuid[])",
                (concept_ids,),
            )

    def concept_course_and_name(self, concept_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select id::text as id, course_id::text as course_id, name, description "
                "from concepts where id=%s",
                (concept_id,),
            ).fetchone()
        return dict(r) if r else None

    def requeue_orphaned_concepts(self) -> int:
        with self._pool.connection() as c:
            return c.execute(
                "update concepts k set content_status='pending' "
                "where content_status in ('queued','generating') and not exists ("
                " select 1 from jobs j where j.kind='generate_concept' "
                " and j.payload->>'concept_id' = k.id::text and j.status in ('queued','running'))"
            ).rowcount

    def delete_course_concepts(self, course_id: str) -> None:
        """Reset roadmap cleanly during reprocess, including stale placement & plans."""
        with self._pool.connection() as c, c.transaction():
            c.execute(
                "update document_chunks set concept_id=null where course_id=%s",
                (course_id,),
            )
            c.execute("delete from placement_sessions where course_id=%s", (course_id,))
            c.execute(
                "update learning_plans set status='superseded' "
                "where course_id=%s and status in ('draft','active')",
                (course_id,),
            )
            c.execute("delete from concepts where course_id=%s", (course_id,))

    def upsert_concept(
        self, course_id: str, name: str, description: str, order_index: int
    ) -> str:
        with self._pool.connection() as c:
            r = c.execute(
                "insert into concepts (course_id, name, description, order_index) "
                "values (%s,%s,%s,%s) on conflict (course_id, name) do update set "
                "description=excluded.description, order_index=excluded.order_index "
                "returning id",
                (course_id, name, description, order_index),
            ).fetchone()
        return str(r["id"])

    def save_roadmap(self, course_id: str, drafts) -> dict[str, str]:
        """All concepts and their prerequisites in ONE transaction and two statements (was one
        database round trip per concept and per edge: ~30 s on a remote database).
        Returns name -> concept id."""
        unique: dict[str, tuple[str, int]] = {}
        for i, d in enumerate(drafts):
            unique.setdefault(d.name, (d.description, i))
        names = list(unique)
        with self._pool.connection() as c, c.transaction():
            rows = c.execute(
                "insert into concepts (course_id, name, description, order_index) "
                "select %s, t.n, t.d, t.o from unnest(%s::text[], %s::text[], %s::int[]) "
                "as t(n, d, o) on conflict (course_id, name) do update set "
                "description=excluded.description, order_index=excluded.order_index "
                "returning id::text as id, name",
                (course_id, names, [unique[n][0] for n in names], [unique[n][1] for n in names]),
            ).fetchall()
            ids = {r["name"]: r["id"] for r in rows}
            edges = {(ids[d.name], ids[p]) for d in drafts for p in d.prerequisites
                     if d.name in ids and p in ids and p != d.name}
            if edges:
                c.execute(
                    "insert into concept_prerequisites (concept_id, prerequisite_id) "
                    "select * from unnest(%s::uuid[], %s::uuid[]) on conflict do nothing",
                    ([e[0] for e in edges], [e[1] for e in edges]),
                )
        return ids

    def add_prerequisite(self, concept_id: str, prerequisite_id: str) -> None:
        with self._pool.connection() as c:
            c.execute(
                "insert into concept_prerequisites values (%s,%s) on conflict do nothing",
                (concept_id, prerequisite_id),
            )

    def prerequisites(self, course_id: str) -> dict[str, list[str]]:
        with self._pool.connection() as c:
            concepts = c.execute(
                "select id from concepts where course_id=%s", (course_id,)
            ).fetchall()
            edges = c.execute(
                "select p.concept_id, p.prerequisite_id from concept_prerequisites p "
                "join concepts k on k.id=p.concept_id where k.course_id=%s",
                (course_id,),
            ).fetchall()
        graph: dict[str, list[str]] = {str(r["id"]): [] for r in concepts}
        for e in edges:
            graph[str(e["concept_id"])].append(str(e["prerequisite_id"]))
        return graph

    def active_stems(self, concept_id: str) -> list[str]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select stem from questions where concept_id=%s and status='active'",
                (concept_id,),
            ).fetchall()
        return [r["stem"] for r in rows]

    def active_stem_vectors(
        self, concept_id: str
    ) -> list[tuple[str, list[float] | None]]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select stem, stem_embedding from questions where concept_id=%s and status='active'",
                (concept_id,),
            ).fetchall()
        out: list[tuple[str, list[float] | None]] = []
        for r in rows:
            emb = r["stem_embedding"]
            if emb is None:
                out.append((r["stem"], None))
            elif isinstance(emb, Vector):
                out.append((r["stem"], [float(x) for x in emb.to_list()]))
            else:
                out.append((r["stem"], [float(x) for x in emb]))
        return out

    def active_evidence(self, concept_id: str) -> list[str]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select evidence_quote from questions "
                "where concept_id=%s and status='active' and evidence_quote is not null",
                (concept_id,),
            ).fetchall()
        return [r["evidence_quote"] for r in rows]

    def count_active(self, concept_id: str) -> int:
        with self._pool.connection() as c:
            return int(
                c.execute(
                    "select count(*) as n from questions where concept_id=%s "
                    "and status='active'",
                    (concept_id,),
                ).fetchone()["n"]
            )

    def save_question(
        self,
        concept_id: str,
        draft: dict,
        status: str,
        verification: dict,
        chunk_ids: list[str],
    ) -> str:
        return self.save_question_with_embedding(
            concept_id, draft, status, verification, chunk_ids, None
        )

    def save_question_with_embedding(
        self,
        concept_id: str,
        draft: dict,
        status: str,
        verification: dict,
        chunk_ids: list[str],
        stem_embedding: list[float] | None = None,
    ) -> str:
        difficulty = float(draft["difficulty"])
        tier = "easy" if difficulty < 0.4 else "medium" if difficulty < 0.7 else "hard"
        checks = verification.get("checks") or {}
        verified = bool(
            verification.get("code_verified")
            or (
                status == "active"
                and checks.get("solver_agrees")
                and checks.get("grounded", True)  # grounding is proven by the solver
            )
        )
        grounded = bool(checks.get("grounded", checks.get("solver_agrees", False)))
        with self._pool.connection() as c:
            r = c.execute(
                "insert into questions (concept_id, stem, options, correct_index, difficulty, "
                "tier, explanation, evidence_quote, source_chunk_ids, status, verification, "
                "origin, verified, grounded, stem_embedding) "
                "values (%s,%s,%s::jsonb,%s,%s,%s,%s,%s,%s::uuid[],%s,%s::jsonb,'auto',%s,%s,%s) returning id",
                (
                    concept_id,
                    draft["stem"],
                    json.dumps(draft["options"]),
                    draft["correct_index"],
                    difficulty,
                    tier,
                    draft.get("explanation", ""),
                    draft["evidence_quote"],
                    chunk_ids,
                    status,
                    json.dumps(verification),
                    verified,
                    grounded,
                    Vector(stem_embedding) if stem_embedding else None,
                ),
            ).fetchone()
        return str(r["id"])


    def add_report(
        self,
        question_id: str,
        user_id: str,
        reason: str,
        note: str | None,
        threshold: int,
    ) -> tuple[int, bool]:
        with self._pool.connection() as c:
            with c.transaction():
                c.execute(
                    "insert into question_reports (question_id, user_id, reason, note) "
                    "values (%s,%s,%s,%s) on conflict (question_id, user_id) do update "
                    "set reason=excluded.reason, note=excluded.note",
                    (question_id, user_id, reason, note),
                )
                n = int(
                    c.execute(
                        "select count(*) as n from question_reports where question_id=%s",
                        (question_id,),
                    ).fetchone()["n"]
                )
                c.execute(
                    "update questions set report_count=%s where id=%s", (n, question_id)
                )
                quarantined = n >= threshold
                if quarantined:
                    c.execute(
                        "update questions set status='quarantined' "
                        "where id=%s and status='active'",
                        (question_id,),
                    )
        return n, quarantined

    # ------------------------------------------------------------ placement test
    def concept_order(self, course_id: str) -> list[str]:
        with self._pool.connection() as c:
            rows = c.execute(
                "select id::text as id from concepts where course_id=%s order by order_index, name",
                (course_id,),
            ).fetchall()
        return [r["id"] for r in rows]

    def save_placement_concepts(self, course_id: str, concept_ids: list[str]) -> list[str]:
        """Stores the concepts of the test once. A later call returns the stored choice, so a
        retry never changes the test."""
        with self._pool.connection() as c, c.transaction():
            c.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"placement:{course_id}",))
            rows = c.execute(
                "select concept_id::text as id from placement_concepts "
                "where course_id=%s order by position", (course_id,),
            ).fetchall()
            if rows:
                return [r["id"] for r in rows]
            for position, concept_id in enumerate(concept_ids):
                c.execute(
                    "insert into placement_concepts (course_id, concept_id, position) "
                    "values (%s,%s,%s)", (course_id, concept_id, position),
                )
        return list(concept_ids)

    def concepts_missing_probe_questions(self, concept_ids: list[str], need: int) -> list[str]:
        if not concept_ids:
            return []
        with self._pool.connection() as c:
            rows = c.execute(
                "select k.id::text as id from concepts k where k.id = any(%s::uuid[]) and "
                "(select count(*) from questions q where q.concept_id=k.id and q.status='active') < %s",
                (concept_ids, need),
            ).fetchall()
        missing = {r["id"] for r in rows}
        return [cid for cid in concept_ids if cid in missing]

    def finalize_course_readiness(self, course_id: str, summary: str | None = None) -> str:
        """The single place that decides when a course becomes `ready`.

        ready   : processing is done and (no level test is needed, or every concept of the test
                  has valid questions): the test is frozen and the course opens.
        waiting : questions are still being generated; the course stays `processing`.
        failed  : a concept of the test has no valid question and nothing is generating one;
                  the course becomes `failed` and can be retried safely.
        Idempotent and serialised per course, so workers and the API can call it any time."""
        with self._pool.connection() as c, c.transaction():
            c.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"placement:{course_id}",))
            course = c.execute("select status from courses where id=%s", (course_id,)).fetchone()
            if not course:
                return "gone"
            tested = c.execute(
                "select concept_id::text as id from placement_concepts "
                "where course_id=%s order by position", (course_id,),
            ).fetchall()
            frozen = c.execute(
                "select count(*) as n from placement_items where course_id=%s", (course_id,),
            ).fetchone()["n"]
            if not tested or frozen:
                decision, picked, detail = "ready", [], None
            else:
                supply, per_concept = [], {}
                for t in tested:
                    rows = c.execute(
                        "select id::text as id, stem, options, correct_index, difficulty, "
                        "explanation from questions where concept_id=%s and status='active'",
                        (t["id"],),
                    ).fetchall()
                    valid = [
                        SimpleNamespace(id=r["id"], difficulty=float(r["difficulty"]))
                        for r in rows
                        if not question_problems(r["stem"], list(r["options"]),
                                                 r["correct_index"], r["explanation"])
                    ]
                    running = c.execute(
                        "select 1 from jobs where kind='generate_concept' and "
                        "payload->>'concept_id'=%s and status in ('queued','running') limit 1",
                        (t["id"],),
                    ).fetchone() is not None
                    per_concept[t["id"]] = valid
                    supply.append(ConceptSupply(t["id"], len(valid), running))
                decision = decide_readiness(supply)
                picked = []
                if decision == "ready":
                    for t in tested:
                        picked += [(t["id"], q.id) for q in pick_questions(per_concept[t["id"]])]
                done = sum(1 for s in supply if s.valid >= QUESTIONS_PER_CONCEPT or
                           (s.valid and not s.generating))
                detail = {
                    "waiting": f"Preparing your level test ({done} of {len(supply)} topics ready)",
                    "failed": "Could not prepare the level test from your material. "
                              "Check that the files contain enough text, then reprocess.",
                }.get(decision)
            if decision == "ready":
                for position, (concept_id, question_id) in enumerate(picked):
                    c.execute(
                        "insert into placement_items (course_id, question_id, concept_id, position) "
                        "values (%s,%s,%s,%s) on conflict do nothing",
                        (course_id, question_id, concept_id, position),
                    )
                c.execute(
                    "update courses set status='ready', status_detail=coalesce(%s, status_detail) "
                    "where id=%s and status='processing'", (summary, course_id),
                )
            elif decision == "waiting":
                c.execute(
                    "update courses set status_detail=%s where id=%s and status='processing'",
                    (detail, course_id),
                )
            elif decision == "failed":
                c.execute(
                    "update courses set status='failed', status_detail=%s "
                    "where id=%s and status='processing'", (detail, course_id),
                )
        return decision
