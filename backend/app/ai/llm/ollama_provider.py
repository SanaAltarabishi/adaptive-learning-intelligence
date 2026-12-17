import json
import logging
from typing import Any, AsyncGenerator
import httpx
from app.ai.llm.base import ChatReply, LLMProvider, ToolCall
from app.core.errors import LLMUnavailableError

log = logging.getLogger(__name__)


class OllamaProvider(LLMProvider):
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout: float,
        *,
        temperature: float = 0.3,
        num_ctx: int = 8192,
        keep_alive: str = "30m",
    ) -> None:
        self._url = base_url.rstrip("/")
        self._model = model
        self._temperature, self._num_ctx, self._keep_alive = (
            temperature,
            num_ctx,
            keep_alive,
        )
        self._client = httpx.AsyncClient(timeout=timeout)
        self.last_stats: dict[str, Any] = {}

    async def _post_chat(self, payload: dict[str, Any]) -> dict[str, Any]:
        payload["think"] = False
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

    async def _post_chat_stream(
        self, payload: dict[str, Any]
    ) -> AsyncGenerator[str, None]:
        payload["think"] = False
        self.last_stats = {}
        try:
            async with self._client.stream(
                "POST", f"{self._url}/api/chat", json=payload
            ) as r:
                r.raise_for_status()
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get("error"):
                        raise ValueError("Ollama reported an error while streaming")
                    if "message" in data and "content" in data["message"]:
                        yield data["message"]["content"]
                    if data.get("done"):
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
                        break
        except (httpx.HTTPError, KeyError, ValueError, json.JSONDecodeError) as exc:
            log.exception("Ollama streaming request failed")
            raise LLMUnavailableError("LLM service is unavailable") from exc

    def _options(self, max_tokens: int | None) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "temperature": self._temperature,
            "num_ctx": self._num_ctx,
        }
        if max_tokens:
            opts["num_predict"] = int(max_tokens)
        return opts

    async def aclose(self) -> None:
        await self._client.aclose()

    async def generate(
        self,
        system: str,
        user: str,
        json_mode: bool | dict = False,
        max_tokens: int | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": self._model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "options": self._options(max_tokens),
            "keep_alive": self._keep_alive,
        }
        if json_mode:  # a dict is a JSON schema: the model can only produce that shape
            payload["format"] = json_mode if isinstance(json_mode, dict) else "json"
        msg = await self._post_chat(payload)
        return str(msg.get("content", ""))

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> ChatReply:
        payload: dict[str, Any] = {
            "model": self._model,
            "stream": False,
            "messages": messages,
            "options": self._options(max_tokens),
            "keep_alive": self._keep_alive,
        }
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
                calls.append(
                    ToolCall(str(fn["name"]), args if isinstance(args, dict) else {})
                )
        return ChatReply(str(msg.get("content", "")), calls, msg)

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> AsyncGenerator[str, None]:
        payload: dict[str, Any] = {
            "model": self._model,
            "stream": True,
            "messages": messages,
            "options": self._options(max_tokens),
            "keep_alive": self._keep_alive,
        }
        if tools:
            payload["tools"] = tools
        async for chunk in self._post_chat_stream(payload):
            yield chunk
