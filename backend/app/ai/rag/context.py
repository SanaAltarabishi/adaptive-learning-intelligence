from dataclasses import dataclass
from app.ai.rag.models import RetrievedChunk


@dataclass(frozen=True)
class Source:
    index: int
    chunk_id: str
    document_id: str
    heading_path: list[str]
    page: int | None


def assemble_context(chunks: list[RetrievedChunk], max_chars: int,
                     start_index: int = 1) -> tuple[str, list[Source]]:
    """Deduplicate, respect a character budget, and number sources for [n] citations.
    `start_index` lets an agent keep numbering stable across several searches."""
    seen: set[str] = set()
    parts: list[str] = []
    sources: list[Source] = []
    used = 0
    for c in chunks:
        key = " ".join(c.content.split())
        if key in seen:
            continue
        if used + len(c.content) > max_chars and parts:
            break
        seen.add(key)
        n = start_index + len(sources)
        where = " > ".join(c.heading_path) if c.heading_path else "-"
        parts.append(f"[{n}] ({c.type}; {where}; page {c.page or '-'})\n{c.content}")
        sources.append(Source(n, c.id, c.document_id, c.heading_path, c.page))
        used += len(c.content)
    return "\n\n".join(parts), sources
#بجهز ال context يلي لح ينبعت لل LLM من ال RAG
# RAG Retrieval → Context Assembly → LLM → Answer with Citations

