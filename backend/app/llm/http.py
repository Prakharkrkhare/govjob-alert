import asyncio
import random

import httpx

from app.llm.base import LLMError

_RETRY_STATUS = {429, 500, 502, 503, 504}


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return min(float(resp.headers.get("retry-after", "")), 60.0)
    except ValueError:
        return None


async def post_json(
    client: httpx.AsyncClient, url: str, *, headers: dict, payload: dict,
    provider: str, max_attempts: int = 4,
) -> dict:
    """POST JSON with backoff on 429/5xx/timeouts. Raises LLMError when attempts are exhausted."""
    last = "unknown error"
    for attempt in range(max_attempts):
        wait: float | None = None
        try:
            resp = await client.post(url, headers=headers, json=payload)
        except httpx.TransportError as e:  # includes timeouts
            last = f"{type(e).__name__}: {e}"
        else:
            if resp.status_code == 200:
                try:
                    return resp.json()
                except ValueError:
                    raise LLMError(f"{provider}: response was not JSON")
            if resp.status_code not in _RETRY_STATUS:
                raise LLMError(f"{provider} HTTP {resp.status_code}: {resp.text[:300]}")
            last = f"HTTP {resp.status_code}: {resp.text[:200]}"
            wait = _retry_after(resp)
        if attempt < max_attempts - 1:
            await asyncio.sleep(wait if wait is not None else min(2 ** attempt * 2, 30) + random.random())
    raise LLMError(f"{provider} failed after {max_attempts} attempts: {last}")
