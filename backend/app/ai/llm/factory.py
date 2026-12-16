from app.ai.llm.base import LLMProvider
from app.ai.llm.ollama_provider import OllamaProvider
from app.core.config import Settings


def build_llm(s: Settings, for_generation: bool = False) -> LLMProvider:
    """for_generation=True uses the optional stronger model/endpoint (offline worker only)."""
    if s.llm_provider != "ollama":
        raise ValueError(f"Unknown LLM provider: {s.llm_provider}")
    model, url = s.ollama_model, s.ollama_base_url
    if for_generation:
        model = s.generation_ollama_model or model
        url = s.generation_ollama_base_url or url
    return OllamaProvider(url, model, s.llm_timeout_seconds, temperature=s.llm_temperature,
                          num_ctx=s.llm_num_ctx, keep_alive=s.llm_keep_alive)


