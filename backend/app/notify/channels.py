"""Delivery channels: email and Telegram. A digest is delivered to every configured channel; the ledger
remembers which channels already succeeded, so a retry only goes to the ones that failed."""
from abc import ABC, abstractmethod
from collections.abc import Callable

from app.notify.base import EmailSender, NotifyError
from app.notify.ledger import Ledger
from app.notify.telegram import TelegramSender, get_telegram_sender
from app.services.messages import DigestMeta, NoticeView, build_email, format_telegram_messages


class Channel(ABC):
    name: str

    @abstractmethod
    async def send(self, views: list[NoticeView], meta: DigestMeta, key: str | None = None,
                   ledger: Ledger | None = None) -> None: ...

    async def send_message(self, subject: str, text: str, html: str, telegram_html: str,
                           key: str | None = None, ledger: Ledger | None = None) -> None:
        """A free-form message (daily study reminders)."""
        raise NotImplementedError

    async def aclose(self) -> None:
        return None


class EmailChannel(Channel):
    name = "email"

    def __init__(self, sender: EmailSender, to: str):
        self.sender, self.to = sender, to

    async def send(self, views, meta, key=None, ledger=None) -> None:
        subject, text, html = build_email(views, meta)
        await self.sender.send(self.to, subject, text, html, key)

    async def send_message(self, subject, text, html, telegram_html, key=None, ledger=None) -> None:
        await self.sender.send(self.to, subject, text, html, key)

    async def aclose(self) -> None:
        await self.sender.aclose()


class TelegramChannel(Channel):
    name = "telegram"

    def __init__(self, sender: TelegramSender, chat_id: str):
        self.sender, self.chat_id = sender, chat_id

    async def send(self, views, meta, key=None, ledger=None) -> None:
        parts = format_telegram_messages(views, meta, self.sender.max_len)
        for i, text in enumerate(parts):
            part_key = f"{key}:p{i}" if key else None
            if part_key and ledger and await ledger.done(part_key, self.name):
                continue                                  # this part already went out on an earlier attempt
            await self.sender.send_text(self.chat_id, text)
            if part_key and ledger:
                await ledger.mark(part_key, self.name)

    async def send_message(self, subject, text, html, telegram_html, key=None, ledger=None) -> None:
        await self.sender.send_text(self.chat_id, telegram_html[: self.sender.max_len])

    async def aclose(self) -> None:
        await self.sender.aclose()


def build_channels(st, email_sender_factory: Callable[[], EmailSender],
                   tg_sender_factory: Callable[[], TelegramSender] | None = None) -> tuple[list[Channel], list[str]]:
    """Channels that are configured AND usable, plus human-readable problems for those that are not."""
    channels: list[Channel] = []
    problems: list[str] = []
    if st.notify_email:
        try:
            channels.append(EmailChannel(email_sender_factory(), st.notify_email))
        except NotifyError as e:
            problems.append(f"email: {e}")
    if st.notify_telegram:
        try:
            channels.append(TelegramChannel((tg_sender_factory or get_telegram_sender)(), st.notify_telegram))
        except NotifyError as e:
            problems.append(f"telegram: {e}")
    return channels, problems


async def send_all(channels: list[Channel], views, meta: DigestMeta, key: str | None,
                   ledger: Ledger | None = None) -> list[str]:
    """Send to every channel that has not delivered this digest yet. Returns errors; empty = all succeeded."""
    errors: list[str] = []
    for ch in channels:
        try:
            if key and ledger and await ledger.done(key, ch.name):
                continue
            await ch.send(views, meta, key, ledger)
            if key and ledger:
                await ledger.mark(key, ch.name)
        except NotifyError as e:
            errors.append(f"{ch.name}: {e}")
        except Exception as e:  # never let one channel's bug skip the others
            errors.append(f"{ch.name}: {type(e).__name__}: {e}")
    return errors
