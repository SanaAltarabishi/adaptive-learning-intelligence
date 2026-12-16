import asyncio

from app.ai.llm.ollama_provider import OllamaProvider


class FakeResponse:
    def raise_for_status(self):
        pass

    def json(self):
        return {"message": {"content": "ok"}}


clients = []


class FakeAsyncClient:
    def __init__(self, *, timeout):
        self.timeout = timeout
        self.posts = []
        self.closed = False
        clients.append(self)

    async def post(self, url, json):
        self.posts.append((url, json))
        return FakeResponse()

    async def aclose(self):
        self.closed = True


def test_provider_reuses_and_closes_http_client(monkeypatch):
    clients.clear()
    monkeypatch.setattr(
        "app.ai.llm.ollama_provider.httpx.AsyncClient",
        FakeAsyncClient,
    )
    provider = OllamaProvider("http://ollama:11434/", "model", 10)

    async def send_requests():
        first = await provider._post_chat({"request": 1})
        second = await provider._post_chat({"request": 2})
        await provider.aclose()
        return first, second

    first, second = asyncio.run(send_requests())

    assert first == second == {"content": "ok"}
    assert len(clients) == 1
    client = clients[0]
    assert len(client.posts) == 2
    assert client.posts[0][0] == "http://ollama:11434/api/chat"
    assert client.closed


def test_lifespan_clears_provider_caches_and_allows_recreation(monkeypatch):
    from app.api import deps
    from app.main import lifespan

    deps.get_llm.cache_clear()
    deps.get_generation_llm.cache_clear()

    class Provider:
        def __init__(self):
            self.close_calls = 0

        async def aclose(self):
            self.close_calls += 1

    shared = Provider()
    replacement = Provider()
    built = iter((shared, shared, replacement))
    monkeypatch.setattr(deps, "build_llm", lambda *args, **kwargs: next(built))

    async def run_lifespan():
        async with lifespan(None):
            assert deps.get_llm() is shared
            assert deps.get_generation_llm() is shared

    try:
        asyncio.run(run_lifespan())

        assert shared.close_calls == 1
        assert deps.get_llm.cache_info().currsize == 0
        assert deps.get_generation_llm.cache_info().currsize == 0
        assert deps.get_llm() is replacement
    finally:
        asyncio.run(deps.close_llm_providers())





def test_json_schema_is_sent_as_the_format_constraint(monkeypatch):
    clients.clear()
    monkeypatch.setattr("app.ai.llm.ollama_provider.httpx.AsyncClient", FakeAsyncClient)
    provider = OllamaProvider("http://ollama:11434", "model", 10)
    schema = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"]}

    async def go():
        await provider.generate("s", "u", json_mode=schema)
        await provider.generate("s", "u", json_mode=True)
        await provider.generate("s", "u")
        await provider.aclose()

    asyncio.run(go())
    sent = [payload for _, payload in clients[0].posts]
    assert sent[0]["format"] == schema and sent[1]["format"] == "json" and "format" not in sent[2]
