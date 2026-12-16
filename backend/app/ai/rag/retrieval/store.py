import hashlib
import json
import logging
from typing import Sequence

from pgvector import Vector

from app.ai.rag.models import Chunk, RetrievedChunk
from app.core.errors import NotFoundError

log = logging.getLogger(__name__)


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ChunkStore:
    def __init__(self, pool) -> None:
        self._pool = pool

    def find_document(self, course_id: str, digest: str) -> str | None:
        with self._pool.connection() as conn:
            row = conn.execute(
                "select id from documents where course_id=%s and content_hash=%s",
                (course_id, digest)).fetchone()
        return str(row["id"]) if row else None

    def save_document(self, course_id: str, title: str, source_uri: str | None, digest: str,
                      chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]) -> str:
        """Single transaction: either the whole document is stored or nothing."""
        with self._pool.connection() as conn:
            with conn.transaction():
                doc = conn.execute(
                    "insert into documents (course_id, title, source_uri, content_hash) "
                    "values (%s,%s,%s,%s) returning id",
                    (course_id, title, source_uri, digest)).fetchone()
                doc_id = doc["id"]
                with conn.cursor() as cur:
                    cur.executemany(
                        "insert into document_chunks (document_id, course_id, chunk_index, content,"
                        " content_type, heading_path, page, metadata, embedding)"
                        " values (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                        [(doc_id, course_id, i, c.content, c.type.value, list(c.heading_path),
                          c.page, json.dumps(c.metadata), Vector(emb))
                         for i, (c, emb) in enumerate(zip(chunks, embeddings))])
        log.info("Stored document %s with %d chunks", doc_id, len(chunks))
        return str(doc_id)

    def list_documents(self, course_id: str) -> list[dict]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "select d.id::text as id, d.title, d.source_uri, d.created_at, "
                "(select count(*) from document_chunks k where k.document_id=d.id)::int as chunks "
                "from documents d where d.course_id=%s order by d.created_at desc",
                (course_id,)).fetchall()
        return [dict(r) for r in rows]

    def count_documents(self, course_id: str) -> int:
        with self._pool.connection() as conn:
            r = conn.execute("select count(*) as n from documents where course_id=%s",
                             (course_id,)).fetchone()
        return int(r["n"])

    def delete_document(self, document_id: str) -> None:
        with self._pool.connection() as conn:
            n = conn.execute("delete from documents where id=%s", (document_id,)).rowcount
        if not n:
            raise NotFoundError("Document not found")

    def hybrid_search(self, course_id: str, query: str, query_embedding: list[float],
                      candidates: int, k: int, concept_id: str | None = None) -> list[RetrievedChunk]:
        with self._pool.connection() as conn:
            rows = conn.execute(
                "select * from match_chunks(%s::vector, %s, %s, %s, %s, 60, %s::uuid)",
                (Vector(query_embedding), query, course_id, candidates, k, concept_id)).fetchall()
        return [
            RetrievedChunk(
                id=str(r["id"]),
                document_id=str(r["document_id"]),
                content=r["content"],
                type=r["content_type"],
                heading_path=list(r["heading_path"] or []),
                page=r["page"],
                rrf_score=float(r["score"]),
                metadata=r["metadata"] or {},
            )
            for r in rows
        ]


