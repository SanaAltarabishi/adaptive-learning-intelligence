from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any]


@dataclass
class ChatReply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw_message: dict[str, Any] = field(default_factory=dict)


class LLMProvider(ABC):
    @abstractmethod
    async def generate(self, system: str, user: str, json_mode: bool = False,
                       max_tokens: int | None = None) -> str:
        """max_tokens caps the OUTPUT length of this call (None = the model's default).
        Each caller sets the budget its answer needs: a verdict is 30 tokens, a concept map
        is thousands; one global cap would truncate the long ones."""

    @abstractmethod
    async def chat(self, messages: list[dict[str, Any]],
                   tools: list[dict[str, Any]] | None = None,
                   max_tokens: int | None = None) -> ChatReply: ...

    @abstractmethod
    async def aclose(self) -> None: ...


