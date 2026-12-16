import asyncio
import logging
import re
from dataclasses import dataclass

from app.ai.llm.base import LLMProvider
from app.ai.rag.context import Source, assemble_context
from app.ai.rag.prompt import build_tutor_prompt
from app.ai.rag.retrieval.relevance import answer_has_evidence_overlap, assess_evidence
from app.ai.rag.retrieval.retriever import HybridRetriever
from app.core.config import get_settings

log = logging.getLogger(__name__)
NO_CONTEXT = "I could not find relevant material for this question in the course content."
_CITE = re.compile(r"\[(\d+)\]")


def sanitize_citations(answer: str, max_n: int) -> str:
    return _CITE.sub(lambda m: m.group(0) if 1 <= int(m.group(1)) <= max_n else "", answer)


@dataclass
class TutorAnswer:
    answer: str
    sources: list[Source]


ANSWER_MAX_TOKENS = 900


class RAGTutor:
    def __init__(self, retriever: HybridRetriever, llm: LLMProvider, context_max_chars: int) -> None:
        self._retriever, self._llm, self._max = retriever, llm, context_max_chars

    async def ask(self, course_id: str, question: str,
                  concept_id: str | None = None) -> TutorAnswer:
        s = get_settings()
        chunks = await asyncio.to_thread(self._retriever.retrieve, course_id, question, concept_id)
        ok, _cov = assess_evidence(
            question,
            chunks,
            min_coverage=s.rag_min_term_coverage,
            min_rerank_score=s.rag_min_rerank_score,
        )
        if (not chunks or not ok) and concept_id:
            chunks = await asyncio.to_thread(self._retriever.retrieve, course_id, question, None)
            ok, _cov = assess_evidence(
                question,
                chunks,
                min_coverage=s.rag_min_term_coverage,
                min_rerank_score=s.rag_min_rerank_score,
            )
        if not ok:
            return TutorAnswer(NO_CONTEXT, [])
        context, sources = assemble_context(chunks, self._max)
        if not sources:
            return TutorAnswer(NO_CONTEXT, [])
        system, user = build_tutor_prompt(question, context)
        raw = await self._llm.generate(system, user, max_tokens=ANSWER_MAX_TOKENS)
        answer = sanitize_citations(raw.strip(), len(sources))
        if not answer or not answer_has_evidence_overlap(answer, chunks, s.rag_min_answer_overlap):
            return TutorAnswer(NO_CONTEXT, [])
        return TutorAnswer(answer, sources)
