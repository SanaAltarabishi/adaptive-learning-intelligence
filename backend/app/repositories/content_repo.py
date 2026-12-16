import json
from typing import Mapping
from pgvector import Vector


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
                " where k.course_id=co.id and q.status='rejected') as rejected_questions "
                "from courses co where co.id=%s",
                (course_id,),
            ).fetchone()
        return dict(r) if r else None

    def course_status_with_job(self, course_id: str) -> dict | None:
        with self._pool.connection() as c:
            r = c.execute(
                "select co.id::text, co.title, co.status, co.status_detail, "
                "(select count(*) from concepts k where k.course_id=co.id) as concepts, "
                "(select count(*) from questions q join concepts k on k.id=q.concept_id "
                " where k.course_id=co.id and q.status='active') as active_questions, "
                "(select count(*) from questions q join concepts k on k.id=q.concept_id "
                " where k.course_id=co.id and q.status='rejected') as rejected_questions, "
                "(select jsonb_build_object('id', j.id::text, 'status', j.status, "
                " 'attempts', j.attempts, 'last_error', j.last_error) "
                " from jobs j where j.kind='process_course' and j.payload->>'course_id'=co.id::text "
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
                and checks.get("grounded")
            )
        )
        grounded = bool(checks.get("grounded", False))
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

    def set_question_status(self, question_id: str, status: str) -> bool:
        with self._pool.connection() as c:
            return bool(
                c.execute(
                    "update questions set status=%s where id=%s", (status, question_id)
                ).rowcount
            )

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
