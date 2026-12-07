from app.config import get_config
from app.llm.base import LLMError, LLMProvider

__all__ = ["LLMError", "LLMProvider", "get_llm"]


def get_llm(provider: str | None = None) -> LLMProvider:
    """Build the configured provider. Raises LLMError if its API key is missing."""
    cfg = get_config()
    name = (provider or cfg.llm_provider).lower()
    if name == "gemini":
        if not cfg.gemini_api_key:
            raise LLMError("GEMINI_API_KEY is not set")
        from app.llm.gemini import GeminiProvider
        return GeminiProvider(cfg.gemini_api_key, cfg.gemini_model, cfg.llm_max_output_tokens)
    if name == "groq":
        if not cfg.groq_api_key:
            raise LLMError("GROQ_API_KEY is not set")
        from app.llm.groq import GroqProvider
        return GroqProvider(cfg.groq_api_key, cfg.groq_model, cfg.llm_max_output_tokens)
    raise LLMError(f"Unknown LLM provider: {name!r}")
