"""Email + Telegram through the real runner (Postgres). Same _test database rules as test_baseline_flow."""
import asyncio

import pytest
from sqlalchemy import select

from app.models import AppSettings, Delivery
from app.notify.base import NotifyError
from app.notify.telegram import TelegramSender
from tests.test_baseline_flow import A, A_NOTICES, TEST_DB, N, World, db, seed

pytestmark = pytest.mark.skipif(not TEST_DB.endswith("_test"),
                                reason="set TEST_DATABASE_URL to a database whose name ends with _test")
run = asyncio.run


class FakeTelegram(TelegramSender):
    def __init__(self, max_len=3500):
        super().__init__("1:x")
        self.max_len, self.sent, self.calls = max_len, [], 0
        self.down = False
        self.fail_on_call: int | None = None      # fail exactly this call number (1-based)

    async def send_text(self, chat_id, text):
        self.calls += 1
        if self.down or self.calls == self.fail_on_call:
            raise NotifyError("telegram down")
        self.sent.append(text)


async def enable_telegram(sf):
    async with sf() as s:
        st = await s.get(AppSettings, 1)
        st.notify_telegram = "123456789"
        await s.commit()


def test_both_channels_get_the_baseline_digest_once():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            await enable_telegram(sf)
            w = World(sf, [A])
            w.tg = FakeTelegram()
            w.llm.by_url[A] = A_NOTICES
            await w.run()
            assert len(w.sender.sent) == 1 and len(w.tg.sent) == 1
            assert "<b>Organization:</b> Org Open" in w.tg.sent[0] and "Org Past" not in w.tg.sent[0]
            async with sf() as s:
                rows = (await s.scalars(select(Delivery))).all()
            assert {d.channel for d in rows} == {"email", "telegram"}
            assert any(d.key.endswith(":p0") and d.channel == "telegram" for d in rows)   # per-part tracking
            await w.run()
            assert len(w.sender.sent) == 1 and len(w.tg.sent) == 1
    run(go())


def test_telegram_failure_never_resends_the_email():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            await enable_telegram(sf)
            w = World(sf, [A])
            w.tg = FakeTelegram()
            w.tg.down = True
            w.llm.by_url[A] = A_NOTICES
            s1 = await w.run()
            assert s1.notify.baseline_failed == 1 and len(w.sender.sent) == 1 and w.tg.sent == []
            assert (await w.sources())[A].baseline_done is False

            w.tg.down = False
            await w.run()                                            # retry: Telegram only
            assert len(w.sender.sent) == 1                           # email NOT sent again
            assert len(w.tg.sent) == 1 and (await w.sources())[A].baseline_done is True
    run(go())


def test_multipart_digest_resumes_at_the_failed_part():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            await enable_telegram(sf)
            w = World(sf, [A])
            w.tg = FakeTelegram(max_len=900)
            w.tg.fail_on_call = 3
            w.llm.by_url[A] = [N(A, f"Org {i:02d}", "Clerk", n=i + 1, last="2026-12-31", opens=f"2026-10-{i + 1:02d}")
                               for i in range(12)]
            await w.run()
            assert len(w.tg.sent) == 2 and (await w.sources())[A].baseline_done is False
            await w.run()
            assert len(set(w.tg.sent)) == len(w.tg.sent) > 3          # no part was sent twice
            joined = "\n".join(w.tg.sent)
            assert all(f"Org {i:02d}\n" in joined for i in range(12))
            assert len(w.sender.sent) == 1 and (await w.sources())[A].baseline_done is True
    run(go())


def test_pending_alert_waits_for_every_channel_and_only_resends_the_failed_one():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            await enable_telegram(sf)
            w = World(sf, [A])
            w.tg = FakeTelegram()
            w.llm.by_url[A] = []
            await w.run()                                            # empty baseline completes

            w.change(A, [N(A, "Org Fresh", "Driver", n=9, last="2026-12-01")], "v2")
            w.tg.down = True
            await w.run()
            assert len(w.sender.sent) == 1 and w.tg.sent == []
            assert (await w.notices())["Org Fresh"].notified_at is None      # not all channels succeeded

            w.tg.down = False
            await w.run(notify_only=True)
            assert len(w.sender.sent) == 1 and len(w.tg.sent) == 1           # only Telegram was retried
            assert (await w.notices())["Org Fresh"].notified_at is not None
    run(go())


def test_unusable_telegram_does_not_block_email_but_is_reported():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            await enable_telegram(sf)                  # no TELEGRAM_BOT_TOKEN in the test env
            w = World(sf, [A])                         # w.tg is None -> real factory -> missing token
            w.llm.by_url[A] = A_NOTICES
            s = await w.run()
            assert len(w.sender.sent) == 1 and (await w.sources())[A].baseline_done is True
            assert s.notify.channel_problems == 1 and "TELEGRAM_BOT_TOKEN" in s.notify.errors[0]
    run(go())
