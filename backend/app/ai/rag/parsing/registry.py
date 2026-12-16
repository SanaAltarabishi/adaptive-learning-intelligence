from pathlib import Path

from app.ai.rag.models import Element
from app.ai.rag.parsing.base import DocumentParser
from app.ai.rag.parsing.docling_parser import DoclingParser
from app.ai.rag.parsing.html_parser import HTMLDocumentParser
from app.ai.rag.parsing.plain_parser import PlainTextParser
from app.core.errors import IngestionError


class ParserRegistry:
    """First parser that supports the file wins. Register new formats here (Open/Closed)."""

    def __init__(self, parsers: list[DocumentParser] | None = None) -> None:
        self._parsers = parsers or [
            PlainTextParser(),
            HTMLDocumentParser(),
            DoclingParser(),
        ]

    def warm_up(self) -> None:
        for p in self._parsers:
            warm = getattr(p, "warm_up", None)
            if callable(warm):
                warm()

    def parse(self, path: Path) -> list[Element]:
        for p in self._parsers:
            if p.supports(path):
                return p.parse(path)
        raise IngestionError(f"Unsupported file type: {path.suffix}")



