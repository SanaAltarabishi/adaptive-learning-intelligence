from dataclasses import dataclass, field
from typing import Any, Callable

from app.ai.rag.context import Source, assemble_context


@dataclass
class AgentContext:
    """Identity and scope are injected by the server. The model can never choose them."""
    user_id: str
    course_id: str
    concept_id: str
    sources: list[Source] = field(default_factory=list)
    tool_calls: int = 0


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    run: Callable[[AgentContext, dict[str, Any]], str]

    def schema(self) -> dict[str, Any]:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description, "parameters": self.parameters}}


def build_stage_tools(retriever, repo, *, p_threshold: float, context_max_chars: int) -> list[Tool]:
    def search(ctx: AgentContext, args: dict[str, Any]) -> str:
        query = str(args.get("query", "")).strip()[:300]
        if not query:
            return "Error: 'query' is required."
        chunks = retriever.retrieve(ctx.course_id, query, ctx.concept_id)
        if not chunks:
            chunks = retriever.retrieve(ctx.course_id, query, None)
        known = {s.chunk_id for s in ctx.sources}
        chunks = [c for c in chunks if c.id not in known]
        text, new = assemble_context(chunks, context_max_chars, start_index=len(ctx.sources) + 1)
        ctx.sources.extend(new)
        return text or "No new relevant material found."

    def progress(ctx: AgentContext, _: dict[str, Any]) -> str:
        entry = repo.mastery(ctx.user_id, ctx.course_id).get(ctx.concept_id)
        if not entry:
            return "The student has not attempted any test on this stage yet."
        p, attempts = entry
        level = "mastered" if p >= p_threshold else "strong" if p >= 0.7 else "developing" if p >= 0.4 else "weak"
        return f"Mastery estimate: {p:.0%} ({level}); test attempts: {attempts}."

    def mistakes(ctx: AgentContext, _: dict[str, Any]) -> str:
        stems = repo.recent_mistakes(ctx.user_id, ctx.concept_id, 5)
        if not stems:
            return "No recent mistakes on this stage."
        return "Recent test questions answered incorrectly:\n" + "\n".join(f"- {s}" for s in stems)

    empty = {"type": "object", "properties": {}}
    return [
        Tool("search_course_material",
             "Search the course material for this stage. Use it for any factual or explanatory "
             "content before answering. Returns numbered passages to cite as [n].",
             {"type": "object", "properties": {"query": {"type": "string",
              "description": "A focused search query"}}, "required": ["query"]}, search),
        Tool("get_my_progress", "Get the student's mastery level on the current stage.", empty, progress),
        Tool("get_my_recent_mistakes",
             "List topics of test questions the student recently got wrong on this stage.", empty, mistakes),
    ]
