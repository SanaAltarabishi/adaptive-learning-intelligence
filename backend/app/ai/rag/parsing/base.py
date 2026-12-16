from pathlib import Path
from typing import Protocol

from app.ai.rag.models import Element


class DocumentParser(Protocol):
    def supports(self, path: Path) -> bool: ...
    def parse(self, path: Path) -> list[Element]: ...


