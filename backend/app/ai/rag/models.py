from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ContentType(str, Enum):
    TEXT = "text"
    CODE = "code"
    TABLE = "table"
    IMAGE = "image"
    EQUATION = "equation"


@dataclass
class Element:
    """Normalized unit produced by any parser, independent of source format."""
    type: ContentType
    content: str
    heading_path: tuple[str, ...] = ()
    page: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Chunk:
    content: str
    type: ContentType
    heading_path: tuple[str, ...] = ()
    page: int | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RetrievedChunk:
    id: str
    document_id: str
    content: str
    type: str
    heading_path: list[str]
    page: int | None
    rrf_score: float
    metadata: dict[str, Any] = field(default_factory=dict)
    cross_encoder_score: float | None = None

    @property
    def score(self) -> float:
        """Backward-compatible alias for the original RRF score."""
        return self.rrf_score

    @score.setter
    def score(self, value: float) -> None:
        self.rrf_score = value


