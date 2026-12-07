from abc import ABC, abstractmethod


class LLMError(Exception):
    """Provider-level failure (auth, rate limit exhausted, bad response)."""


class LLMProvider(ABC):
    """Swappable LLM backend. Implementations return the model's raw text (expected to be JSON)."""

    name: str = "llm"

    @abstractmethod
    async def complete_json(self, system: str, user: str) -> str: ...

    async def aclose(self) -> None:  # override if the provider owns resources
        return None

    async def __aenter__(self) -> "LLMProvider":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()
