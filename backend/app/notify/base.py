from abc import ABC, abstractmethod


class NotifyError(Exception):
    """A notification could not be delivered (or the channel is not configured)."""


class EmailSender(ABC):
    @abstractmethod
    async def send(self, to: str, subject: str, text: str, html: str,
                   idempotency_key: str | None = None) -> None: ...

    async def aclose(self) -> None:
        return None
