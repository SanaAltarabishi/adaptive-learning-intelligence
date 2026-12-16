import sys
from types import ModuleType

from app.ai.rag.models import RetrievedChunk
from app.ai.rag.retrieval.reranker import CrossEncoderReranker, NoopReranker


def _chunk(chunk_id: str, rrf_score: float, cross_encoder_score: float | None = None):
    return RetrievedChunk(
        chunk_id,
        "document-id",
        chunk_id,
        "text",
        [],
        None,
        rrf_score,
        cross_encoder_score=cross_encoder_score,
    )


def test_cross_encoder_reranker_preserves_rrf_and_attaches_scores(monkeypatch):
    class FakeCrossEncoder:
        def __init__(self, model_name):
            self.model_name = model_name

        def predict(self, pairs):
            assert [text for _, text in pairs] == ["first", "second", "third"]
            return [0.2, 0.9, 0.5]

    fake_module = ModuleType("sentence_transformers")
    fake_module.CrossEncoder = FakeCrossEncoder
    monkeypatch.setitem(sys.modules, "sentence_transformers", fake_module)

    chunks = [_chunk("first", 0.11), _chunk("second", 0.22), _chunk("third", 0.33)]
    reranker = CrossEncoderReranker("fake-model")

    ranked = reranker.rerank("query", chunks, top_k=2)

    assert [chunk.id for chunk in ranked] == ["second", "third"]
    assert [chunk.rrf_score for chunk in ranked] == [0.22, 0.33]
    assert [chunk.cross_encoder_score for chunk in ranked] == [0.9, 0.5]
    assert [chunk.cross_encoder_score for chunk in chunks] == [None, None, None]


def test_noop_reranker_preserves_order_and_both_scores():
    chunks = [_chunk("first", 0.11, 0.91), _chunk("second", 0.22)]

    ranked = NoopReranker().rerank("query", chunks, top_k=1)

    assert ranked == chunks[:1]
    assert ranked[0] is chunks[0]
    assert ranked[0].rrf_score == 0.11
    assert ranked[0].cross_encoder_score == 0.91


def test_score_remains_a_backward_compatible_rrf_alias():
    chunk = _chunk("chunk", 0.42)

    assert chunk.score == chunk.rrf_score == 0.42

    chunk.score = 0.84

    assert chunk.rrf_score == 0.84


