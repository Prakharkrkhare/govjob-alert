import asyncio
import json
from datetime import date

import httpx
import pytest

from app.config import AppConfig
from app.notify import telegram as tg_mod
from app.notify.base import NotifyError
from app.notify.telegram import TelegramSender, get_telegram_sender
from app.routers.settings import SettingsUpdate
from app.services.messages import DigestMeta, NoticeView, format_telegram_messages

run = asyncio.run


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def nosleep(*a, **k):
        return None
    monkeypatch.setattr(tg_mod.asyncio, "sleep", nosleep)


def sender(handler):
    return TelegramSender("123:ABC", httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def view(i=0, **kw):
    base = dict(organization=f"Org {i}", region="UP", designation="Clerk", vacancies=10, opens=date(2026, 3, 1),
                last_date=date(2026, 12, 15), apply_link="https://x.gov.in/apply", source_link="https://x.gov.in/n")
    base.update(kw)
    return NoticeView(**base)


# ------------------------------------------------------------------ settings

def test_chat_id_validation():
    assert SettingsUpdate(notify_telegram=" 123456789 ").notify_telegram == "123456789"
    assert SettingsUpdate(notify_telegram="-1001234567890").notify_telegram == "-1001234567890"
    assert SettingsUpdate(notify_telegram="").notify_telegram is None
    with pytest.raises(ValueError):
        SettingsUpdate(notify_telegram="@myname")


# ------------------------------------------------------------------ message formatting

def test_single_message_layout_and_escaping():
    (msg,) = format_telegram_messages([view(1, organization="A & B <Dept>", region=None)])
    assert msg.startswith("<b>GovJob Alert: new opening</b>")
    assert "<b>Organization:</b> A &amp; B &lt;Dept&gt;" in msg and "<b>Region:</b> Not mentioned" in msg
    assert "<b>Last date:</b> 15 Dec 2026" in msg


def test_long_digest_is_split_without_splitting_notices():
    views = [view(i) for i in range(20)]
    meta = DigestMeta("baseline", "SSC & Co", more=5, more_url="https://dash.example.com/n?a=1&b=2")
    parts = format_telegram_messages(views, meta, limit=900)
    assert len(parts) > 3 and all(len(p) <= 900 for p in parts)
    assert parts[0].startswith("<b>GovJob Alert: 20 current openings from SSC &amp; Co</b>")
    assert all("(cont.)</b>" in p.split("\n")[0] for p in parts[1:])
    joined = "\n".join(parts)
    assert all(joined.count(f"<b>Organization:</b> Org {i}\n") == 1 for i in range(20))
    assert "+5 more - view all: https://dash.example.com/n?a=1&amp;b=2" in parts[-1]
    assert sum("+5 more" in p for p in parts) == 1


def test_huge_values_are_clipped_not_broken():
    (msg,) = format_telegram_messages([view(1, organization="X" * 5000, apply_link="https://x.gov.in/" + "a" * 5000)])
    assert len(msg) < 3500 and "…" in msg and msg.count("<b>") == msg.count("</b>")


# ------------------------------------------------------------------ sender

def test_send_payload_and_success():
    seen = {}

    def handler(req):
        seen["url"], seen["body"] = str(req.url), json.loads(req.content)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 1}})

    run(sender(handler).send_text("123456789", "<b>hi</b>"))
    assert seen["url"] == "https://api.telegram.org/bot123:ABC/sendMessage"
    assert seen["body"] == {"chat_id": "123456789", "text": "<b>hi</b>", "parse_mode": "HTML",
                            "disable_web_page_preview": True}


def test_rate_limit_is_retried_using_retry_after():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={"ok": False, "error_code": 429,
                                             "description": "Too Many Requests: retry after 2",
                                             "parameters": {"retry_after": 2}})
        return httpx.Response(200, json={"ok": True})

    run(sender(handler).send_text("123456789", "x"))
    assert calls["n"] == 2


def test_errors_have_actionable_hints_and_never_leak_the_token():
    def chat_missing(req):
        return httpx.Response(400, json={"ok": False, "description": "Bad Request: chat not found"})

    with pytest.raises(NotifyError, match="press Start"):
        run(sender(chat_missing).send_text("123456789", "x"))

    def bad_token(req):
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized"})

    with pytest.raises(NotifyError, match="TELEGRAM_BOT_TOKEN"):
        run(sender(bad_token).send_text("123456789", "x"))

    def boom(req):
        raise httpx.ConnectError("failed to connect to https://api.telegram.org/bot123:ABC/sendMessage")

    with pytest.raises(NotifyError) as e:
        run(sender(boom).send_text("123456789", "x"))
    assert "123:ABC" not in str(e.value) and "3 attempts" in str(e.value)


def test_bad_chat_id_is_rejected_before_any_request():
    def handler(req):
        raise AssertionError("no request expected")

    with pytest.raises(NotifyError, match="numeric"):
        run(sender(handler).send_text("@name", "x"))


def test_factory_needs_a_token():
    with pytest.raises(NotifyError, match="TELEGRAM_BOT_TOKEN"):
        get_telegram_sender(AppConfig(telegram_bot_token=None))
    assert get_telegram_sender(AppConfig(telegram_bot_token="1:x")).name == "telegram"
