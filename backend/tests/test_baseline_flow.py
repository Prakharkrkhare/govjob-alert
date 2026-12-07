"""End-to-end runner tests against a real Postgres.

    createdb govjob_test      # name MUST end with _test: the tables are dropped and recreated
    TEST_DATABASE_URL=postgresql+asyncpg://govjob:govjob@localhost:5432/govjob_test pytest -q
"""
import asyncio
import json
import os
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.enums import SourceStatus, SourceType
from app.llm.base import LLMProvider
from app.models import AppSettings, Application, Base, Job, Notice, RunLog, Source
from app.notify.base import EmailSender, NotifyError
from app.notify.channels import EmailChannel
from app.services.bulk import bulk_import, parse_bulk
from app.services.fetcher import FetchedContent, FetchError, hash_text
from app.services.notifier import send_current_openings
from app.services.runner import run_checks

TEST_DB = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = pytest.mark.skipif(not TEST_DB.endswith("_test"),
                                reason="set TEST_DATABASE_URL to a database whose name ends with _test")

run = asyncio.run
NOW = datetime(2026, 10, 30, 6, 30, tzinfo=timezone.utc)    # 12:00 IST on 2026-10-30
TODAY = date(2026, 10, 30)
A, B = "https://a.gov.in/jobs", "https://b.gov.in/jobs"


# ------------------------------------------------------------------ fakes

class FakeFetcher:
    def __init__(self, pages):
        self.pages = dict(pages)

    async def fetch(self, url):
        v = self.pages[url]
        if isinstance(v, Exception):
            raise v
        return v


class FakeLLM(LLMProvider):
    name = "fake"

    def __init__(self):
        self.by_url: dict[str, list[dict]] = {}
        self.calls = 0

    async def complete_json(self, system, user):
        self.calls += 1
        url = re.search(r"SOURCE_URL: (\S+)", user).group(1)
        return json.dumps({"notices": self.by_url.get(url, [])})


class FakeSender(EmailSender):
    def __init__(self):
        self.sent, self.attempts, self.down = [], 0, False

    async def send(self, to, subject, text, html, idempotency_key=None):
        self.attempts += 1
        if self.down:
            raise NotifyError("provider down")
        self.sent.append({"to": to, "subject": subject, "text": text, "html": html, "key": idempotency_key})

    async def aclose(self):
        return None


def page(url, extra=""):
    text = f"Recruitment page for {url}. " + "Details of notices and eligibility. " * 20 + extra
    links = [("Notice", f"{url}/n/{i}") for i in range(1, 40)] + [("Apply", f"{url}/apply")]
    return FetchedContent(url, url, "html", text, links, hash_text(text), "httpx", "t")


def N(base, org, designation="Clerk", *, n=1, type="recruitment", last=None, opens=None, exam=None, region=None):
    return {"notice_type": type, "region": region, "organization": org, "designation": designation, "last_date": last,
            "application_open_date": opens, "exam_date": exam, "notice_link": f"{base}/n/{n}",
            "application_link": f"{base}/apply"}


@asynccontextmanager
async def db():
    engine = create_async_engine(TEST_DB)
    async with engine.begin() as c:
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


class World:
    def __init__(self, sf, urls):
        self.sf = sf
        self.fetcher = FakeFetcher({u: page(u) for u in urls})
        self.llm, self.sender = FakeLLM(), FakeSender()
        self.tg = None                                        # optional fake Telegram sender

    async def run(self, **kw):
        kw.setdefault("force", True)
        return await run_checks(session_factory=self.sf, fetcher=self.fetcher, llm=self.llm, sender=self.sender, tg_sender=self.tg,
                                now=kw.pop("now", NOW), send_interval=0, log=lambda m: None, **kw)

    def change(self, url, notices, marker):
        self.llm.by_url[url] = notices
        self.fetcher.pages[url] = page(url, marker)

    async def sources(self):
        async with self.sf() as s:
            return {x.url: x for x in (await s.scalars(select(Source))).all()}

    async def notices(self):
        async with self.sf() as s:
            return {x.organization: x for x in (await s.scalars(select(Notice))).all()}


async def seed(sf, urls, *, silent=False, email="me@example.com", other=False, digest=True):
    async with sf() as s:
        s.add(AppSettings(id=1, notify_email=email, digest_mode=digest, notify_other_types=other))
        for u in urls:
            s.add(Source(url=u, label=u.split("//")[1].split("/")[0], type=SourceType.webpage, keywords=[],
                         baseline_silent=silent))
        await s.commit()


A_NOTICES = [
    N(A, "Org Open", "Clerk", n=1, last="2026-12-01"),                      # open
    N(A, "Org Past", "Clerk", n=2, last="2026-10-01"),                      # closed
    N(A, "Org Recent", "Assistant", n=3, opens="2026-10-20"),               # no last date, opened 10 days ago
    N(A, "Org Stale", "Assistant", n=4, opens="2026-08-01"),                # no last date, opened 90 days ago
    N(A, "Org Result", "Clerk", n=5, type="result", last="2026-12-01"),     # not a recruitment notice
    N(A, "Org NoDates", "Peon", n=6),                                       # nothing to show it is current
]


# ------------------------------------------------------------------ 8a. first run sends only open notices

def test_first_run_sends_only_open_notices_in_one_digest():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = A_NOTICES
            summary = await w.run()

            assert summary.new_notices == 6 and summary.notify.baseline_digests == 1
            assert len(w.sender.sent) == 1
            mail = w.sender.sent[0]
            assert mail["subject"] == "GovJob Alert: 2 current openings from a.gov.in"
            for org in ("Org Open", "Org Recent"):
                assert org in mail["text"]
            for org in ("Org Past", "Org Stale", "Org Result", "Org NoDates"):
                assert org not in mail["text"]

            notices = await w.notices()
            assert len(notices) == 6                                  # ALL saved
            for org in ("Org Open", "Org Recent"):
                assert notices[org].notified_at is not None and notices[org].baseline_skipped is False
            for org in ("Org Past", "Org Stale", "Org Result", "Org NoDates"):
                assert notices[org].notified_at is None and notices[org].baseline_skipped is True
            assert (await w.sources())[A].baseline_done is True
    run(go())


# ------------------------------------------------------------------ 8b. second run sends nothing

def test_second_run_with_no_changes_sends_nothing_and_skips_llm():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = A_NOTICES
            await w.run()
            s2 = await w.run()
            assert s2.unchanged == 1 and w.llm.calls == 1
            assert len(w.sender.sent) == 1 and s2.new_notices == 0
            s3 = await w.run(ignore_hash=True)                         # LLM runs again, same notices
            assert w.llm.calls == 2 and s3.new_notices == 0 and len(w.sender.sent) == 1
    run(go())


def test_later_checks_alert_only_on_newly_inserted_notices():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = A_NOTICES
            await w.run()
            w.change(A, A_NOTICES + [N(A, "Org New", "Driver", n=7, last="2026-11-30")], "changed")
            s = await w.run()
            assert s.new_notices == 1 and len(w.sender.sent) == 2
            second = w.sender.sent[1]
            assert second["subject"] == "New job: Driver - Org New"
            assert "Org Open" not in second["text"] and "Org Past" not in second["text"]
            await w.run()
            assert len(w.sender.sent) == 2                              # delivered once, never again
    run(go())


# ------------------------------------------------------------------ 8c. failed send leaves baseline_done false

def test_failed_send_keeps_baseline_open_and_retries_without_refetching_llm():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = A_NOTICES
            w.sender.down = True
            s1 = await w.run()
            assert s1.notify.baseline_failed == 1 and w.sender.sent == []
            src = (await w.sources())[A]
            assert src.baseline_done is False and src.last_status == SourceStatus.ok
            notices = await w.notices()
            assert len(notices) == 6                                    # saved anyway
            assert all(x.notified_at is None and x.baseline_skipped is False for x in notices.values())

            w.sender.down = False
            s2 = await w.run()                                          # page unchanged -> no LLM, digest retried
            assert w.llm.calls == 1 and s2.unchanged == 1
            assert len(w.sender.sent) == 1 and "Org Open" in w.sender.sent[0]["text"]
            assert (await w.sources())[A].baseline_done is True
            notices = await w.notices()
            assert notices["Org Past"].baseline_skipped is True
    run(go())


def test_fetch_failure_keeps_baseline_open_then_completes():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = A_NOTICES
            w.fetcher.pages[A] = FetchError("HTTP 500")
            s1 = await w.run()
            src = (await w.sources())[A]
            assert s1.failed == 1 and src.baseline_done is False and src.consecutive_failures == 1
            assert w.sender.attempts == 0
            w.fetcher.pages[A] = page(A)
            await w.run()
            src = (await w.sources())[A]
            assert src.baseline_done is True and src.consecutive_failures == 0 and len(w.sender.sent) == 1
    run(go())


def test_not_due_run_still_retries_a_failed_baseline_digest():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = A_NOTICES
            w.sender.down = True
            await w.run()
            w.sender.down = False
            early = datetime(2026, 10, 31, 2, 0, tzinfo=timezone.utc)    # 07:30 IST, before check_hour 8
            s = await w.run(force=False, now=early)
            assert s.ran_checks is False and w.llm.calls == 1
            assert len(w.sender.sent) == 1 and (await w.sources())[A].baseline_done is True
    run(go())


# ------------------------------------------------------------------ 8d. bulk import with send_initial=false

def test_bulk_import_send_initial_false_sends_nothing_but_later_notices_alert():
    async def go():
        async with db() as sf:
            async with sf() as s:
                s.add(AppSettings(id=1, notify_email="me@example.com"))
                await s.commit()
            async with sf() as s:
                res = await bulk_import(s, parse_bulk(f"{A}\n{B}\n{A}"), send_initial=False)
            assert (res.added, res.skipped, res.invalid) == (2, 1, 0)

            w = World(sf, [A, B])
            w.llm.by_url[A] = A_NOTICES
            w.llm.by_url[B] = [N(B, "Org B", "Clerk", n=1, last="2026-12-15")]
            summary = await w.run()
            assert w.sender.sent == [] and summary.new_notices == 7
            srcs = await w.sources()
            assert all(x.baseline_done for x in srcs.values())
            assert all(x.baseline_skipped and x.notified_at is None for x in (await w.notices()).values())

            w.change(B, w.llm.by_url[B] + [N(B, "Org B2", "Peon", n=2, last="2026-12-20")], "changed")
            await w.run()
            assert len(w.sender.sent) == 1 and "Org B2" in w.sender.sent[0]["text"]
            assert "Org B " not in w.sender.sent[0]["text"]
    run(go())


def test_bulk_import_default_sends_one_digest_per_source():
    async def go():
        async with db() as sf:
            async with sf() as s:
                s.add(AppSettings(id=1, notify_email="me@example.com"))
                await s.commit()
            async with sf() as s:
                await bulk_import(s, parse_bulk(f"{A}\n{B}"))            # send_initial defaults to True
            w = World(sf, [A, B])
            w.llm.by_url[A] = A_NOTICES
            w.llm.by_url[B] = [N(B, "Org B", "Clerk", n=1, last="2026-12-15")]
            await w.run()
            assert len(w.sender.sent) == 2
            assert {m["subject"] for m in w.sender.sent} == {
                "GovJob Alert: 2 current openings from a.gov.in", "GovJob Alert: 1 current opening from b.gov.in"}
    run(go())


# ------------------------------------------------------------------ extras: cap, other types, resend, exam date

def test_digest_cap_shows_20_and_links_to_dashboard_for_the_rest():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = [N(A, f"Org {i:02d}", "Clerk", n=i + 1, last="2026-12-31", opens=f"2026-10-{i + 1:02d}")
                               for i in range(25)]
            await w.run()
            text = w.sender.sent[0]["text"]
            sid = (await w.sources())[A].id
            assert "Org 24" in text and "Org 05" in text and "Org 04" not in text
            assert text.rstrip().endswith(f"+5 more - view all: https://dash.example.com/notices?source_id={sid}")
            notices = await w.notices()
            assert sum(1 for x in notices.values() if x.notified_at) == 20
            assert all(notices[f"Org {i:02d}"].baseline_skipped for i in range(5))     # never alert later
            await w.run()
            assert len(w.sender.sent) == 1
    run(go())


def test_other_types_stay_silent_by_default_and_use_a_separate_digest_when_enabled():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = []
            await w.run()                                               # baseline completes (nothing to send)
            assert w.sender.sent == [] and (await w.sources())[A].baseline_done is True

            extra = [N(A, "Org Result", "Clerk", n=1, type="result"),
                     N(A, "Org Fresh", "Clerk", n=2, last="2026-12-01")]
            w.change(A, extra, "v2")
            await w.run()
            assert len(w.sender.sent) == 1 and "Org Fresh" in w.sender.sent[0]["text"]     # result: stored, silent
            assert "Org Result" not in w.sender.sent[0]["text"]

            async with sf() as s:
                st = await s.get(AppSettings, 1)
                st.notify_other_types = True
                await s.commit()
            await w.run(notify_only=True)
            assert len(w.sender.sent) == 2
            other = w.sender.sent[1]
            assert other["subject"] == "GovJob Alert: 1 other update"
            assert "Type: Result" in other["text"] and "Org Fresh" not in other["text"]
    run(go())


def test_resend_current_repeats_the_digest_without_touching_flags():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = A_NOTICES
            await w.run()
            before = {k: (v.notified_at, v.baseline_skipped) for k, v in (await w.notices()).items()}
            async with sf() as s:
                src = await s.scalar(select(Source))
                out = await send_current_openings(s, src, [EmailChannel(w.sender, "me@example.com")],
                                                  today=TODAY, dashboard_url=None)
            assert out == {"sent": True, "shown": 2, "more": 0}
            assert len(w.sender.sent) == 2 and w.sender.sent[1]["key"] is None
            assert "Org Open" in w.sender.sent[1]["text"] and "Org Past" not in w.sender.sent[1]["text"]
            assert before == {k: (v.notified_at, v.baseline_skipped) for k, v in (await w.notices()).items()}
    run(go())


def test_revealed_exam_date_updates_notice_and_enqueues_plan_regeneration():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = [N(A, "Org Open", "Clerk", n=1, last="2026-12-01")]
            await w.run()
            async with sf() as s:
                nid = await s.scalar(select(Notice.id))
                s.add(Application(notice_id=nid, applied_on=TODAY, daily_hours=2, language="English"))
                await s.commit()
            w.change(A, [N(A, "Org Open", "Clerk", n=1, last="2026-12-01", exam="2027-01-20")], "exam announced")
            s = await w.run()
            assert s.new_notices == 0 and s.exam_date_updates == 1 and len(w.sender.sent) == 1   # no new alert
            async with sf() as s2:
                assert (await s2.scalar(select(Notice.exam_date))) == date(2027, 1, 20)
                job = await s2.scalar(select(Job))
                assert job.type == "regenerate_plan" and job.payload["reason"] == "exam_date_changed"
    run(go())


def test_run_log_and_failure_counters():
    async def go():
        async with db() as sf:
            await seed(sf, [A, B])
            w = World(sf, [A, B])
            w.llm.by_url[A] = A_NOTICES
            w.fetcher.pages[B] = FetchError("HTTP 404")
            await w.run()
            await w.run()
            srcs = await w.sources()
            assert srcs[B].consecutive_failures == 2 and srcs[B].last_error == "HTTP 404"
            assert srcs[A].consecutive_failures == 0
            async with sf() as s:
                logs = (await s.scalars(select(RunLog).order_by(RunLog.id))).all()
            assert len(logs) == 2 and all(r.finished_at for r in logs)
            assert logs[0].failures == 1 and logs[0].new_notices == 6
            assert logs[0].details["failed"][0]["url"] == B
    run(go())


# ------------------------------------------------------------------ ported: digest off, no channel, expiry, lock

def test_digest_off_sends_one_message_per_new_notice_after_baseline():
    async def go():
        async with db() as sf:
            await seed(sf, [A], digest=False)
            w = World(sf, [A])
            w.llm.by_url[A] = []
            await w.run()                                                   # empty baseline
            w.change(A, [N(A, f"Org {i}", "Clerk", n=i, last="2026-12-01") for i in (1, 2, 3)], "v2")
            await w.run()
            assert len(w.sender.sent) == 3 and len({m["key"] for m in w.sender.sent}) == 3
    run(go())


def test_new_notice_with_passed_deadline_is_saved_but_not_alerted():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = []
            await w.run()
            w.change(A, [N(A, "Org Late", "Clerk", n=1, last="2026-10-01")], "v2")
            s = await w.run()
            assert s.new_notices == 1 and w.sender.sent == []
            assert (await w.notices())["Org Late"].notified_at is None
    run(go())


def test_no_email_configured_keeps_baseline_and_alerts_pending_until_configured():
    async def go():
        async with db() as sf:
            await seed(sf, [A], email=None)
            w = World(sf, [A])
            w.llm.by_url[A] = A_NOTICES
            s = await w.run()
            assert s.notify.not_configured == 1 and w.sender.sent == []
            assert (await w.sources())[A].baseline_done is False
            async with sf() as ses:
                st = await ses.get(AppSettings, 1)
                st.notify_email = "me@example.com"
                await ses.commit()
            await w.run()
            assert len(w.sender.sent) == 1 and (await w.sources())[A].baseline_done is True
    run(go())


def test_concurrent_run_is_refused_by_advisory_lock():
    from sqlalchemy import text
    from app.services.runner import LOCK_KEY

    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            async with sf() as holder:
                conn = await holder.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
                await conn.execute(text("SELECT pg_advisory_lock(:k)"), {"k": LOCK_KEY})
                try:
                    s = await w.run()
                    assert s.reason == "another run is in progress" and not s.ran_checks
                finally:
                    await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
    run(go())


def test_region_found_later_fills_the_gap_but_never_overwrites():
    async def go():
        async with db() as sf:
            await seed(sf, [A])
            w = World(sf, [A])
            w.llm.by_url[A] = [N(A, "Org Open", "Clerk", n=1, last="2026-12-01")]
            await w.run()
            assert (await w.notices())["Org Open"].region is None
            w.change(A, [N(A, "Org Open", "Clerk", n=1, last="2026-12-01", region="Uttar Pradesh")], "v2")
            await w.run()
            assert (await w.notices())["Org Open"].region == "Uttar Pradesh"
            w.change(A, [N(A, "Org Open", "Clerk", n=1, last="2026-12-01", region="Kerala")], "v3")
            await w.run()
            assert (await w.notices())["Org Open"].region == "Uttar Pradesh"      # first value kept
    run(go())
