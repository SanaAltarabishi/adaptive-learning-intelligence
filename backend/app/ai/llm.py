"""llm (merged module)."""

import asyncio
import httpx
import json
import logging
import os
import time
from abc import ABC, abstractmethod
from app.core.config import Settings
from app.core.errors import LLMUnavailableError
from dataclasses import dataclass, field
from typing import Any, AsyncGenerator


# ==================== base ====================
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
    async def generate(
        self,
        system: str,
        user: str,
        json_mode: bool | dict = False,
        max_tokens: int | None = None,
    ) -> str:
        """json_mode=True asks for any JSON object; passing a JSON-schema dict constrains the
        output to exactly that shape. max_tokens caps the OUTPUT length of this call (None = the model's default).
        Each caller sets the budget its answer needs: a verdict is 30 tokens, a concept map
        is thousands; one global cap would truncate the long ones."""

    @abstractmethod
    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> ChatReply: ...

    @abstractmethod
    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> AsyncGenerator[str, None]: ...

    @abstractmethod
    async def aclose(self) -> None: ...


# ==================== ollama_provider ====================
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


# ==================== openai-compatible (Groq / Gemini / OpenRouter / Cerebras ...) ====================
class OpenAICompatProvider(LLMProvider):
    """Any /chat/completions endpoint. Used for FREE hosted tiers; the caller chains it in
    front of Ollama (see FallbackProvider). Concurrency is capped so free-tier RPM limits
    are not hit by the worker."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 60.0,
        *,
        temperature: float = 0.3,
        max_concurrency: int = 2,
        name: str = "cloud",
        reasoning_effort: str = "",
    ) -> None:
        self._url, self._model, self._temperature = (
            base_url.rstrip("/"),
            model,
            temperature,
        )
        self.name = name
        self._reasoning = (reasoning_effort or "").strip()
        self._client = httpx.AsyncClient(
            timeout=timeout, headers={"Authorization": f"Bearer {api_key}"}
        )
        self._sem = asyncio.Semaphore(max(1, max_concurrency))
        self._schema_ok = True  # flips to False if the endpoint rejects json_schema
        self.last_stats: dict[str, Any] = {}

    async def _send(self, body: dict[str, Any]) -> httpx.Response:
        """POST with a short retry on transient 5xx (e.g. Gemini 503 when overloaded)."""
        r: httpx.Response | None = None
        for delay in (0, 2.0, 5.0):
            if delay:
                await asyncio.sleep(delay)
            r = await self._client.post(f"{self._url}/chat/completions", json=body)
            if r.status_code not in (500, 502, 503, 504):
                break
        return r

    async def _post(
        self,
        messages: list[dict[str, Any]],
        json_mode: bool | dict,
        max_tokens: int | None,
    ) -> str:
        body: dict[str, Any] = {
            "model": self._model,
            "messages": messages,
            "temperature": self._temperature,
            "stream": False,
        }
        if self._reasoning:
            body["reasoning_effort"] = self._reasoning
        if max_tokens:
            # thinking tokens are counted inside max_tokens: leave room so the answer is not cut
            body["max_tokens"] = int(max_tokens) + (1024 if self._reasoning else 0)
        use_schema = isinstance(json_mode, dict) and self._schema_ok
        if use_schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "out", "schema": json_mode},
            }
        elif json_mode:
            body["response_format"] = {"type": "json_object"}
        async with self._sem:
            try:
                r = await self._send(body)
                if r.status_code in (400, 422) and "reasoning_effort" in body:
                    body.pop("reasoning_effort")  # endpoint/model does not accept it
                    self._reasoning = ""
                    r = await self._send(body)
                if r.status_code in (400, 422) and "response_format" in body:
                    if use_schema:
                        self._schema_ok = False
                    body["response_format"] = {"type": "json_object"}
                    if isinstance(json_mode, dict):
                        body["messages"] = [dict(m) for m in messages]
                        body["messages"][0]["content"] += (
                            "\nReturn ONLY JSON matching this JSON schema: "
                            + json.dumps(json_mode)
                        )
                    r = await self._send(body)
                if r.status_code == 429:
                    wait = r.headers.get("retry-after", "")
                    self.retry_after = (
                        float(wait) if wait.replace(".", "", 1).isdigit() else 0.0
                    )
                r.raise_for_status()
                data = r.json()
                usage = data.get("usage") or {}
                self.last_stats = {
                    "prompt_eval_count": usage.get("prompt_tokens", 0),
                    "eval_count": usage.get("completion_tokens", 0),
                }
                text = str(data["choices"][0]["message"].get("content") or "")
                if (
                    not text.strip()
                ):  # e.g. the whole budget went into thinking: try the next provider
                    raise ValueError("empty completion")
                return text
            except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
                log.warning("%s request failed: %s", self.name, exc)
                raise LLMUnavailableError(f"{self.name} unavailable") from exc

    retry_after: float = 0.0

    async def generate(
        self,
        system: str,
        user: str,
        json_mode: bool | dict = False,
        max_tokens: int | None = None,
    ) -> str:
        msgs = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        return await self._post(msgs, json_mode, max_tokens)

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> ChatReply:
        return ChatReply(await self._post(messages, False, max_tokens))

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> AsyncGenerator[str, None]:
        yield (await self.chat(messages, tools, max_tokens)).content

    async def aclose(self) -> None:
        await self._client.aclose()


class FallbackProvider(LLMProvider):
    """Tries providers in order (free cloud tiers first, local Ollama last). A provider that
    fails is skipped for `cooldown` seconds (longer after a 429 with Retry-After)."""

    def __init__(self, providers: list[LLMProvider], cooldown: float = 90.0) -> None:
        if not providers:
            raise ValueError("FallbackProvider needs at least one provider")
        self._ps, self._cool = providers, cooldown
        self._down_until = [0.0] * len(providers)
        self.last_stats: dict[str, Any] = {}
        self.last_used = ""

    def _order(self) -> list[int]:
        now = time.monotonic()
        up = [i for i in range(len(self._ps)) if now >= self._down_until[i]]
        return up or [
            len(self._ps) - 1
        ]  # everything cooling down: still try the last (local)

    def _mark_down(self, i: int) -> None:
        wait = max(self._cool, float(getattr(self._ps[i], "retry_after", 0.0) or 0.0))
        if i < len(self._ps) - 1:  # never bench the final local fallback
            self._down_until[i] = time.monotonic() + min(wait, 900.0)

    async def _run(self, fn):
        last: Exception | None = None
        for i in self._order():
            p = self._ps[i]
            try:
                out = await fn(p)
                self.last_stats = getattr(p, "last_stats", {}) or {}
                self.last_used = getattr(p, "name", type(p).__name__)
                return out
            except LLMUnavailableError as exc:
                last = exc
                self._mark_down(i)
                log.warning(
                    "LLM provider %s failed, trying next", getattr(p, "name", i)
                )
        raise LLMUnavailableError("all LLM providers failed") from last

    async def generate(
        self,
        system: str,
        user: str,
        json_mode: bool | dict = False,
        max_tokens: int | None = None,
    ) -> str:
        return await self._run(
            lambda p: p.generate(system, user, json_mode, max_tokens)
        )

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> ChatReply:
        return await self._run(lambda p: p.chat(messages, tools, max_tokens))

    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int | None = None,
    ) -> AsyncGenerator[str, None]:
        last: Exception | None = None
        for i in self._order():
            started = False
            try:
                async for chunk in self._ps[i].chat_stream(messages, tools, max_tokens):
                    started = True
                    yield chunk
                return
            except LLMUnavailableError as exc:
                last = exc
                if started:  # cannot switch provider mid-answer
                    raise
                self._mark_down(i)
        raise LLMUnavailableError("all LLM providers failed") from last

    async def aclose(self) -> None:
        for p in self._ps:
            await p.aclose()


# ==================== factory ====================
def _opt(s: Settings, name: str, default: str = "") -> str:
    val = getattr(s, name, None)
    if val is None or val == "":
        val = os.environ.get(name.upper(), default)
    return str(val or "")


def build_llm(s: Settings, for_generation: bool = False) -> LLMProvider:
    """Free cloud tiers (if keys are configured) -> local Ollama as the last resort.
    for_generation=True uses the optional stronger model/endpoint (offline worker only).
    """
    if s.llm_provider not in ("ollama", "auto"):
        raise ValueError(f"Unknown LLM provider: {s.llm_provider}")
    model, url = s.ollama_model, s.ollama_base_url
    if for_generation:
        model = s.generation_ollama_model or model
        url = s.generation_ollama_base_url or url
    local = OllamaProvider(
        url,
        model,
        s.llm_timeout_seconds,
        temperature=s.llm_temperature,
        num_ctx=s.llm_num_ctx,
        keep_alive=s.llm_keep_alive,
    )
    chain: list[LLMProvider] = []
    cloud_timeout = float(_opt(s, "cloud_timeout_seconds", "45") or 45)
    conc = int(_opt(s, "cloud_max_concurrency", "2") or 2)
    for n in ("cloud", "cloud2"):
        key, base, mdl = (
            _opt(s, f"{n}_api_key"),
            _opt(s, f"{n}_base_url"),
            _opt(s, f"{n}_model"),
        )
        if key and base and mdl:
            chain.append(
                OpenAICompatProvider(
                    base,
                    key,
                    mdl,
                    cloud_timeout,
                    temperature=s.llm_temperature,
                    max_concurrency=conc,
                    name=n,
                    reasoning_effort=_opt(s, f"{n}_reasoning_effort"),
                )
            )
    if not chain:
        return local
    chain.append(local)
    return FallbackProvider(chain, cooldown=20.0)
