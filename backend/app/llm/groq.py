import httpx

from app.llm.base import LLMError, LLMProvider
from app.llm.http import post_json


class GroqProvider(LLMProvider):
    name = "groq"
    URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(self, api_key: str, model: str, max_output_tokens: int = 8192,
                 client: httpx.AsyncClient | None = None):
        self.api_key = api_key
        self.model = model
        self.max_output_tokens = max_output_tokens
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(90.0))

    async def complete_json(self, system: str, user: str) -> str:
        data = await post_json(
            self._client,
            self.URL,
            headers={"Authorization": f"Bearer {self.api_key}"},
            payload={
                "model": self.model,
                "temperature": 0,
                "max_tokens": self.max_output_tokens,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            },
            provider="Groq",
        )
        try:
            text = data["choices"][0]["message"]["content"] or ""
        except (KeyError, IndexError, TypeError):
            raise LLMError("Groq returned an unexpected response shape")
        if not text:
            raise LLMError("Groq returned empty text")
        return text

    async def aclose(self) -> None:
        await self._client.aclose()
