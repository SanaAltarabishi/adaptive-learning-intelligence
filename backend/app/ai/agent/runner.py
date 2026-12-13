import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any

from app.ai.agent.tools import AgentContext, Tool
from app.ai.llm.base import LLMProvider
from app.ai.rag.context import Source

log = logging.getLogger(__name__)
_CITE = re.compile(r"\[(\d+)\]")
FINALIZE = "Now answer the student using the information gathered. Do not call any more tools."


@dataclass
class AgentResult:
    answer: str
    sources: list[Source]
    steps: int
    tool_calls: int


def sanitize_citations(answer: str, max_n: int) -> str:
    """Remove [n] markers that do not correspond to a retrieved source (hallucinated citations)."""
    return _CITE.sub(lambda m: m.group(0) if 1 <= int(m.group(1)) <= max_n else "", answer)


class AgentRunner:
    """Bounded tool loop. The model chooses tools; code owns scope, limits and side effects."""

    def __init__(self, llm: LLMProvider, tools: list[Tool], max_steps: int, tool_max_chars: int) -> None:
        self._llm = llm
        self._tools = {t.name: t for t in tools}
        self._schemas = [t.schema() for t in tools]
        self._max_steps, self._max_chars = max_steps, tool_max_chars

    async def _execute(self, ctx: AgentContext, name: str, args: dict[str, Any]) -> str:
        tool = self._tools.get(name)
        if tool is None:
            return f"Error: unknown tool '{name}'."
        ctx.tool_calls += 1
        try:
            out = await asyncio.to_thread(tool.run, ctx, args)
        except Exception:  # noqa: BLE001 - tool failures must not crash the conversation
            log.exception("Tool %s failed", name)
            return "Error: the tool failed."
        return out[: self._max_chars]

    async def run(self, system: str, history: list[dict[str, str]], user_message: str,
                  ctx: AgentContext) -> AgentResult:
        messages: list[dict[str, Any]] = [{"role": "system", "content": system}, *history,
                                          {"role": "user", "content": user_message}]
        steps = 0
        for _ in range(self._max_steps):
            steps += 1
            reply = await self._llm.chat(messages, self._schemas)
            if not reply.tool_calls:
                return AgentResult(sanitize_citations(reply.content.strip(), len(ctx.sources)),
                                   ctx.sources, steps, ctx.tool_calls)
            messages.append(reply.raw_message or {"role": "assistant", "content": reply.content})
            for call in reply.tool_calls:
                result = await self._execute(ctx, call.name, call.arguments)
                messages.append({"role": "tool", "tool_name": call.name, "content": result})
        messages.append({"role": "user", "content": FINALIZE})
        final = await self._llm.chat(messages, None)
        return AgentResult(sanitize_citations(final.content.strip(), len(ctx.sources)),
                           ctx.sources, steps, ctx.tool_calls)
