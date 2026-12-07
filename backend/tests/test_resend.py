import asyncio
import json

import httpx
import pytest

from app.notify import resend as resend_mod
from app.notify.base import NotifyError
from app.notify.resend import ResendEmailSender

run = asyncio.run


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def nosleep(*a, **k):
        return None
    monkeypatch.setattr(resend_mod.asyncio, "sleep", nosleep)


def sender(handler):
    return ResendEmailSender("key", "Me <me@x.dev>", client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_success_sends_expected_payload_and_idempotency_key():
    seen = {}

    def handler(req):
        seen["auth"] = req.headers["authorization"]
        seen["idem"] = req.headers.get("idempotency-key")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={"id": "1"})

    run(sender(handler).send("a@b.co", "Subj", "text", "<p>html</p>", idempotency_key="k1"))
    assert seen["auth"] == "Bearer key" and seen["idem"] == "k1"
    assert seen["body"] == {"from": "Me <me@x.dev>", "to": ["a@b.co"], "subject": "Subj",
                            "text": "text", "html": "<p>html</p>"}


def test_retries_429_then_succeeds():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(429) if calls["n"] == 1 else httpx.Response(200, json={})

    run(sender(handler).send("a@b.co", "s", "t", "h"))
    assert calls["n"] == 2


def test_client_error_is_not_retried():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(403, json={"message": "domain not verified"})

    with pytest.raises(NotifyError, match="403"):
        run(sender(handler).send("a@b.co", "s", "t", "h"))
    assert calls["n"] == 1


def test_gives_up_after_three_server_errors():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(500)

    with pytest.raises(NotifyError, match="3 attempts"):
        run(sender(handler).send("a@b.co", "s", "t", "h"))
    assert calls["n"] == 3
