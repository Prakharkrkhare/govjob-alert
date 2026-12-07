"""Telegram alerts through the official Bot API (free; https://core.telegram.org/bots).

Limits that matter here: ~1 message/second per chat, 4096 characters per message. A bot cannot start a
conversation, so you press Start in your bot once; after that it can message you at any time."""
import asyncio
import re
import time

import httpx

from app.notify.base import NotifyError

_RETRY = {429, 500, 502, 503, 504}
CHAT_ID_RE = re.compile(r"^-?\d{3,20}$")


class TelegramSender:
    name = "telegram"
    max_len = 3500        # Telegram allows 4096; markup is counted too, so keep a margin
    interval = 1.1        # at most ~1 message per second per chat

    def __init__(self, token: str, client: httpx.AsyncClient | None = None):
        self.token = token
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0))
        self._last = 0.0
        self._lock = asyncio.Lock()

    @property
    def url(self) -> str:
        return f"https://api.telegram.org/bot{self.token}/sendMessage"

    async def _throttle(self) -> None:
        if self.interval <= 0:
            return
        async with self._lock:
            gap = self.interval - (time.monotonic() - self._last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._last = time.monotonic()

    async def send_text(self, chat_id: str, text: str) -> None:
        """`text` is Telegram-flavoured HTML (see messages.format_telegram_messages)."""
        if not CHAT_ID_RE.match(str(chat_id or "")):
            raise NotifyError("notify_telegram must be your numeric Telegram chat id "
                              "(run: python -m app.cli telegram-chat)")
        payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        last = "unknown error"
        for attempt in range(3):
            wait: float | None = None
            await self._throttle()
            try:
                resp = await self._client.post(self.url, json=payload)
            except httpx.TransportError as e:
                # str(e) can contain the request URL, which contains the token - never include it
                last = type(e).__name__
            else:
                data = {}
                try:
                    data = resp.json()
                except ValueError:
                    pass
                if resp.status_code == 200 and data.get("ok"):
                    return
                if resp.status_code not in _RETRY:
                    raise NotifyError(self._explain(resp.status_code, data))
                last = f"HTTP {resp.status_code}: {data.get('description') or resp.text[:150]}"
                wait = (data.get("parameters") or {}).get("retry_after")
                wait = min(float(wait), 60.0) if wait is not None else None
            if attempt < 2:
                await asyncio.sleep(wait if wait is not None else 2 ** attempt)
        raise NotifyError(f"telegram failed after 3 attempts: {last}")

    @staticmethod
    def _explain(status: int, data: dict) -> str:
        desc = str(data.get("description") or "")
        hint = ""
        if status == 401:
            hint = " - the bot token is wrong or revoked (check TELEGRAM_BOT_TOKEN)"
        elif "chat not found" in desc.lower():
            hint = " - open your bot in Telegram and press Start, then run: python -m app.cli telegram-chat --save"
        elif status == 403:
            hint = " - the bot was blocked or never started; unblock it and press Start"
        return f"Telegram HTTP {status}: {desc}{hint}"

    async def aclose(self) -> None:
        await self._client.aclose()


def get_telegram_sender(cfg=None) -> TelegramSender:
    from app.config import get_config
    cfg = cfg or get_config()
    if not cfg.telegram_bot_token:
        raise NotifyError("TELEGRAM_BOT_TOKEN is not set")
    return TelegramSender(cfg.telegram_bot_token)
