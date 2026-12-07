from app.config import get_config
from app.notify.base import EmailSender, NotifyError
from app.notify.telegram import TelegramSender, get_telegram_sender

__all__ = ["EmailSender", "NotifyError", "TelegramSender", "get_email_sender", "get_telegram_sender"]


def get_email_sender() -> EmailSender:
    cfg = get_config()
    if not cfg.resend_api_key:
        raise NotifyError("RESEND_API_KEY is not set")
    from app.notify.resend import ResendEmailSender
    return ResendEmailSender(cfg.resend_api_key, cfg.email_from)
