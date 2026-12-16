import logging
from dataclasses import replace

from app.ai.rag.models import RetrievedChunk

log = logging.getLogger(__name__)


class CrossEncoderReranker:
    def __init__(self, model_name: str) -> None:
        from sentence_transformers import CrossEncoder
        self._model = CrossEncoder(model_name)

    def rerank(self, query: str, chunks: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]:
        if not chunks:
            return []
        scores = self._model.predict([(query, c.content) for c in chunks])
        ranked = sorted(zip(chunks, scores), key=lambda x: float(x[1]), reverse=True)
        return [
            replace(chunk, cross_encoder_score=float(score))
            for chunk, score in ranked[:top_k]
        ]


class NoopReranker:
    def rerank(self, query: str, chunks: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]:
        return chunks[:top_k]


