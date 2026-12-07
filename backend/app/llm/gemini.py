import httpx

from app.llm.base import LLMError, LLMProvider
from app.llm.http import post_json


class GeminiProvider(LLMProvider):
    name = "gemini"
    BASE = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(self, api_key: str, model: str, max_output_tokens: int = 8192,
                 client: httpx.AsyncClient | None = None):
        self.api_key = api_key
        self.model = model
        self.max_output_tokens = max_output_tokens
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(90.0))

    async def complete_json(self, system: str, user: str) -> str:
        gen: dict = {
            "temperature": 0,
            "responseMimeType": "application/json",
            "maxOutputTokens": self.max_output_tokens,
        }
        # 2.5 Flash "thinks" by default (slower, billed). Extraction doesn't need it.
        if "2.5" in self.model and "pro" not in self.model:
            gen["thinkingConfig"] = {"thinkingBudget": 0}

        data = await post_json(
            self._client,
            f"{self.BASE}/models/{self.model}:generateContent",
            headers={"x-goog-api-key": self.api_key},
            payload={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": gen,
            },
            provider="Gemini",
        )
        cands = data.get("candidates") or []
        if not cands:
            raise LLMError(f"Gemini returned no candidates (promptFeedback={data.get('promptFeedback')})")
        parts = (cands[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text:
            raise LLMError(f"Gemini returned empty text (finishReason={cands[0].get('finishReason')})")
        return text

    async def aclose(self) -> None:
        await self._client.aclose()
