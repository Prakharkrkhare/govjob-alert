import asyncio

import httpx

from app.notify.base import EmailSender, NotifyError


class ResendEmailSender(EmailSender):
    URL = "https://api.resend.com/emails"

    def __init__(self, api_key: str, from_addr: str, client: httpx.AsyncClient | None = None,
                 max_attempts: int = 3):
        self.api_key = api_key
        self.from_addr = from_addr
        self.max_attempts = max_attempts
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0))

    async def send(self, to: str, subject: str, text: str, html: str,
                   idempotency_key: str | None = None) -> None:
        headers = {"Authorization": f"Bearer {self.api_key}"}
        if idempotency_key:  # a retry after a timeout cannot double-send within Resend's key window
            headers["Idempotency-Key"] = idempotency_key
        payload = {"from": self.from_addr, "to": [to], "subject": subject, "text": text, "html": html}

        last = "unknown error"
        for attempt in range(self.max_attempts):
            wait: float | None = None
            try:
                resp = await self._client.post(self.URL, headers=headers, json=payload)
            except httpx.TransportError as e:
                last = f"{type(e).__name__}: {e}"
            else:
                if 200 <= resp.status_code < 300:
                    return
                if resp.status_code not in (429, 500, 502, 503, 504):
                    raise NotifyError(f"Resend HTTP {resp.status_code}: {resp.text[:300]}")
                last = f"HTTP {resp.status_code}: {resp.text[:200]}"
                try:
                    wait = min(float(resp.headers.get("retry-after", "")), 30.0)
                except ValueError:
                    wait = None
            if attempt < self.max_attempts - 1:
                await asyncio.sleep(wait if wait is not None else 2 ** attempt)
        raise NotifyError(f"Resend failed after {self.max_attempts} attempts: {last}")

    async def aclose(self) -> None:
        await self._client.aclose()
