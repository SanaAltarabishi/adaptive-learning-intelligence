"""embeddings (merged module).

"""
import logging
from typing import (Protocol)


# ==================== base ====================
class Embedder(Protocol):
    dim: int

    def embed_passages(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


# ==================== st_embedder ====================
log = logging.getLogger(__name__)


class SentenceTransformerEmbedder:
    """Multilingual E5 embedder. E5 models require 'query: ' / 'passage: ' prefixes."""

    def __init__(self, model_name: str, dim: int, batch_size: int = 32, threads: int = 0) -> None:
        import os

        from sentence_transformers import SentenceTransformer
        if threads <= 0:  # auto: leave half of the cores to the API, Ollama and the browser
            threads = max(1, (os.cpu_count() or 2) // 2)
        try:
            import torch

            torch.set_num_threads(threads)
        except Exception:  # noqa: BLE001 - torch always exists with sentence-transformers
            pass
        try:
            # Cached model: load it without any network call. Every online check goes to
            # huggingface.co and cost ~30 s in your worker log when the connection is slow.
            self._model = SentenceTransformer(model_name, local_files_only=True)
        except Exception:  # noqa: BLE001 - not downloaded yet: fetch it once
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
