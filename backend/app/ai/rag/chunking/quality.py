from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import isfinite

from app.ai.rag.models import Chunk, Element

DEFAULT_QUALITY_WEIGHTS = {
    "size_compliance": 0.25,
    "content_cohesion": 0.25,
    "block_integrity": 0.30,
    "fragmentation": 0.20,
}


@dataclass(frozen=True)
class ChunkQuality:
    size_compliance: float
    content_cohesion: float
    block_integrity: float
    tiny_chunk_rate: float
    score: float


class ChunkQualityEvaluator:
    """Fast structural quality proxy; it deliberately avoids semantic embeddings."""

    def __init__(self, weights: Mapping[str, float] | None = None) -> None:
        self.weights = dict(DEFAULT_QUALITY_WEIGHTS)
        if weights:
            unknown = set(weights) - set(self.weights)
            if unknown:
                raise ValueError(f"Unknown chunk quality weights: {sorted(unknown)}")
            self.weights.update(weights)
        if any(not isfinite(value) or value < 0 for value in self.weights.values()):
            raise ValueError("Chunk quality weights must be finite and non-negative")
        if sum(self.weights.values()) == 0:
            raise ValueError("At least one chunk quality weight must be positive")

    def evaluate(
        self,
        elements: Sequence[Element],
        chunks: Sequence[Chunk],
        max_chars: int,
        min_chunk_chars: int | None = None,
    ) -> ChunkQuality:
        if not chunks:
            return ChunkQuality(0.0, 0.0, 0.0, 1.0, 0.0)

        minimum = min_chunk_chars
        if minimum is None:
            minimum = max(1, min(120, max_chars // 5))

        size_compliance = sum(len(chunk.content) <= max_chars for chunk in chunks) / len(chunks)
        tiny_chunk_rate = sum(
            len(chunk.content) < minimum for chunk in chunks
        ) / len(chunks)

        boundary_scores = []
        for chunk in chunks[:-1]:
            content = chunk.content
            end = len(content)
            while end and content[end - 1].isspace():
                end -= 1
            if end == 0:
                boundary_scores.append(0.0)
            elif content[end - 1] in ".!?؟。;:":
                boundary_scores.append(1.0)
            else:
                boundary_scores.append(0.5)
        content_cohesion = (
            sum(boundary_scores) / len(boundary_scores) if boundary_scores else 1.0
        )

        blocks = [
            element.content
            for element in elements
            if element.content.strip() and len(element.content) <= max_chars
        ]
        intact_blocks = sum(
            any(block in chunk.content for chunk in chunks) for block in blocks
        )
        block_integrity = intact_blocks / len(blocks) if blocks else 1.0

        denominator = sum(self.weights.values())
        score = (
            self.weights["size_compliance"] * size_compliance
            + self.weights["content_cohesion"] * content_cohesion
            + self.weights["block_integrity"] * block_integrity
            + self.weights["fragmentation"] * (1.0 - tiny_chunk_rate)
        ) / denominator
        return ChunkQuality(
            size_compliance=size_compliance,
            content_cohesion=content_cohesion,
            block_integrity=block_integrity,
            tiny_chunk_rate=tiny_chunk_rate,
            score=score,
        )


