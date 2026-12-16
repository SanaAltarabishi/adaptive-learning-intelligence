import logging

from app.ai.rag.embeddings.base import Embedder
from app.ai.rag.models import RetrievedChunk
from app.ai.rag.retrieval.store import ChunkStore

log = logging.getLogger(__name__)


class HybridRetriever:
    """Vector + full-text (RRF in SQL), course- or concept-scoped, then optional reranking."""

    def __init__(self, store: ChunkStore, embedder: Embedder, reranker, candidates: int,
                 top_k: int) -> None:
        self._store, self._embedder, self._reranker = store, embedder, reranker
        self._candidates, self._top_k = candidates, top_k

    def retrieve(self, course_id: str, query: str,
                 concept_id: str | None = None) -> list[RetrievedChunk]:
        emb = self._embedder.embed_query(query)
        found = self._store.hybrid_search(course_id, query, emb, self._candidates,
                                          self._candidates, concept_id)
        result = self._reranker.rerank(query, found, self._top_k)
        log.info("retrieved %d candidates -> %d after rerank (concept=%s)",
                 len(found), len(result), concept_id)
        return result


