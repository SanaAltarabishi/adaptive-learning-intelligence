import asyncio
import logging
from dataclasses import dataclass

from app.ai.llm.base import LLMProvider
from app.ai.rag.context import Source, assemble_context
from app.ai.rag.prompt import build_tutor_prompt
from app.ai.rag.retrieval.retriever import HybridRetriever

log = logging.getLogger(__name__)
NO_CONTEXT = "I could not find relevant material for this question in the course content."


@dataclass
class TutorAnswer:
    answer: str
    sources: list[Source]


class RAGTutor:
    def __init__(self, retriever: HybridRetriever, llm: LLMProvider, context_max_chars: int) -> None:
        self._retriever, self._llm, self._max = retriever, llm, context_max_chars

    async def ask(self, course_id: str, question: str,
                  concept_id: str | None = None) -> TutorAnswer:
        chunks = await asyncio.to_thread(self._retriever.retrieve, course_id, question, concept_id)
        if not chunks and concept_id:
            chunks = await asyncio.to_thread(self._retriever.retrieve, course_id, question, None)
        context, sources = assemble_context(chunks, self._max)
        if not sources:
            return TutorAnswer(NO_CONTEXT, [])
        system, user = build_tutor_prompt(question, context)
        answer = await self._llm.generate(system, user)
        return TutorAnswer(answer, sources)
