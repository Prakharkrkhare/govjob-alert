"""Web search for Stage 7 research. Tavily (https://tavily.com, free tier 1,000 searches/month)."""
from abc import ABC, abstractmethod
from dataclasses import dataclass

import httpx


class SearchError(Exception):
    pass


@dataclass
class SearchHit:
    title: str
    url: str
    content: str = ""
    score: float = 0.0


class SearchProvider(ABC):
    name = "search"

    @abstractmethod
    async def search(self, query: str, *, max_results: int = 5, include_domains: list[str] | None = None,
                     exclude_domains: list[str] | None = None) -> list[SearchHit]: ...

    async def aclose(self) -> None:
        return None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.aclose()


class TavilySearch(SearchProvider):
    name = "tavily"
    URL = "https://api.tavily.com/search"

    def __init__(self, api_key: str, client: httpx.AsyncClient | None = None):
        self.api_key = api_key
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0))

    async def search(self, query, *, max_results=5, include_domains=None, exclude_domains=None):
        payload: dict = {"query": query[:380], "max_results": max_results, "search_depth": "basic",
                         "include_answer": False}
        if include_domains:
            payload["include_domains"] = include_domains
        if exclude_domains:
            payload["exclude_domains"] = exclude_domains
        last = "unknown error"
        for _ in range(2):
            try:
                resp = await self._client.post(self.URL, json=payload,
                                               headers={"Authorization": f"Bearer {self.api_key}"})
            except httpx.TransportError as e:
                last = type(e).__name__
                continue
            if resp.status_code == 200:
                data = resp.json()
                return [SearchHit(r.get("title") or r.get("url", ""), r["url"], (r.get("content") or "")[:1200],
                                  float(r.get("score") or 0)) for r in data.get("results", []) if r.get("url")]
            if resp.status_code in (401, 403):
                raise SearchError(f"Tavily HTTP {resp.status_code}: check TAVILY_API_KEY")
            if resp.status_code == 432 or resp.status_code == 433:
                raise SearchError("Tavily plan limit reached")
            last = f"HTTP {resp.status_code}: {resp.text[:150]}"
            if resp.status_code not in (429, 500, 502, 503, 504):
                break
        raise SearchError(f"Tavily search failed: {last}")

    async def aclose(self):
        await self._client.aclose()


class NullSearch(SearchProvider):
    """Used when TAVILY_API_KEY is unset: research still runs (notice text + LLM), with no web resources."""
    name = "none"

    async def search(self, query, **kw):
        return []


def get_search() -> SearchProvider:
    from app.config import get_config
    key = get_config().tavily_api_key
    return TavilySearch(key) if key else NullSearch()
