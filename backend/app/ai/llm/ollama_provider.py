import json
import logging
from typing import Any

import httpx

from app.ai.llm.base import ChatReply, LLMProvider, ToolCall
from app.core.errors import LLMUnavailableError

log = logging.getLogger(__name__)


class OllamaProvider(LLMProvider):
    def __init__(self, base_url: str, model: str, timeout: float) -> None:
        self._url = base_url.rstrip("/")
        self._model = model
        self._client = httpx.AsyncClient(timeout=timeout)
        self.last_stats: dict[str, Any] = {}

    async def _post_chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        self.last_stats = {}
        try:
            r = await self._client.post(f"{self._url}/api/chat", json=payload)
            r.raise_for_status()
            data = r.json()
            self.last_stats = {
                key: data[key]
                for key in (
                    "total_duration",
                    "load_duration",
                    "prompt_eval_count",
                    "eval_count",
                    "eval_duration",
                )
                if key in data
            }
            return dict(data["message"])
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            log.exception("Ollama request failed")
            raise LLMUnavailableError("LLM service is unavailable") from exc

    async def aclose(self) -> None:
        await self._client.aclose()

    async def generate(self, system: str, user: str, json_mode: bool = False) -> str:
        payload: dict[str, Any] = {
            "model": self._model, "stream": False,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
        }
        if json_mode:
            payload["format"] = "json"
        msg = await self._post_chat(payload)
        return str(msg.get("content", ""))

    async def chat(self, messages: list[dict[str, Any]],
                   tools: list[dict[str, Any]] | None = None) -> ChatReply:
        payload: dict[str, Any] = {"model": self._model, "stream": False, "messages": messages}
        if tools:
            payload["tools"] = tools
        msg = await self._post_chat(payload)
        calls: list[ToolCall] = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if fn.get("name"):
                calls.append(ToolCall(str(fn["name"]), args if isinstance(args, dict) else {}))
        return ChatReply(str(msg.get("content", "")), calls, msg)

# if we can use the if status code 200 > so we can start handle and not waiting the entire stuff to finish then to start ?