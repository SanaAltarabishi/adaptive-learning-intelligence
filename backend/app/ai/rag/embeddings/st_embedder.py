import logging

log = logging.getLogger(__name__)


class SentenceTransformerEmbedder:
    """Multilingual E5 embedder. E5 models require 'query: ' / 'passage: ' prefixes."""

    def __init__(self, model_name: str, dim: int, batch_size: int = 32) -> None:
        from sentence_transformers import SentenceTransformer
        self._model = SentenceTransformer(model_name)
        actual = self._model.get_sentence_embedding_dimension()
        if actual != dim:
            raise ValueError(f"Model dim {actual} != configured EMBEDDING_DIM {dim}")
        self.dim = dim
        self._batch = batch_size

    def embed_passages(self, texts: list[str]) -> list[list[float]]:
        vecs = self._model.encode([f"passage: {t}" for t in texts], batch_size=self._batch,
                                  normalize_embeddings=True, show_progress_bar=False)
        return vecs.tolist()

    def embed_query(self, text: str) -> list[float]:
        return self._model.encode(f"query: {text}", normalize_embeddings=True).tolist()


