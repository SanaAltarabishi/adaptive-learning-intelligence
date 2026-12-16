from collections.abc import Mapping

from app.ai.rag.chunking import strategies as S
from app.ai.rag.chunking.quality import ChunkQualityEvaluator
from app.ai.rag.models import Chunk, ContentType, Element


class ChunkRouter:
    """Adapt text splitting to block structure and retain specialized block handling."""

    def __init__(
        self,
        max_chars: int = 1200,
        overlap: int = 150,
        quality_weights: Mapping[str, float] | None = None,
    ) -> None:
        if max_chars < 1:
            raise ValueError("max_chars must be at least 1")
        self.max_chars, self.overlap = max_chars, overlap
        self._quality_evaluator = ChunkQualityEvaluator(quality_weights)

    def chunk(self, elements: list[Element]) -> list[Chunk]:
        out: list[Chunk] = []
        buffer: list[Element] = []

        def flush() -> None:
            if buffer:
                out.extend(
                    S.chunk_text(
                        buffer,
                        self.max_chars,
                        self.overlap,
                        self._quality_evaluator,
                    )
                )
                buffer.clear()

        for e in elements:
            if not e.content.strip():
                continue
            if e.type == ContentType.TEXT:
                buffer.append(e); continue
            if e.type == ContentType.CODE:
                related_text = (
                    buffer[-1]
                    if buffer
                    and buffer[-1].heading_path == e.heading_path
                    and buffer[-1].page == e.page
                    else None
                )
                flush()
                code_chunks = S.chunk_code(e, self.max_chars)
                if related_text is not None:
                    self._attach_text_context(code_chunks, related_text)
                out.extend(code_chunks)
            elif e.type == ContentType.TABLE:
                flush()
                out.extend(S.chunk_table(e, self.max_chars))
            else:
                flush()
                out.extend(S.chunk_atomic(e))
        flush()
        return out

    def _attach_text_context(
        self, code_chunks: list[Chunk], text_element: Element
    ) -> None:
        if not code_chunks or not text_element.content.strip():
            return

        context_limit = max(1, min(200, self.max_chars // 4))
        context = text_element.content[-context_limit:]
        if len(text_element.content) > len(context):
            boundary = context.find(" ")
            if boundary >= 0:
                context = context[boundary + 1 :]
        context = context.strip()
        if not context:
            return

        first = code_chunks[0]
        available = self.max_chars - len(first.content) - 2
        if len(context) > available:
            if available <= 0:
                first.metadata["associated_text_context_omitted"] = True
                return
            context = context[-available:]
            boundary = context.find(" ")
            if boundary >= 0:
                context = context[boundary + 1 :]
            context = context.strip()
            if not context:
                first.metadata["associated_text_context_omitted"] = True
                return

        first.content = f"{context}\n\n{first.content}"
        first.metadata["source_content_types"] = ["text", ContentType.CODE.value]
        if text_element.metadata:
            first.metadata["associated_text_metadata"] = dict(text_element.metadata)


