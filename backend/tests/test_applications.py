"""Stage 7 against Postgres: research job -> resources + plan, re-plan, API, reminders."""
import asyncio
import json
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import func, select

from app.db import get_session
from app.enums import ApplicationStatus, JobStatus, NoticeType, SourceType, TaskType
from app.llm.base import LLMProvider
from app.main import app
from app.models import AppSettings, Application, Job, Notice, Resource, Source, StudyPlanItem
from app.notify.base import EmailSender
from app.routers import applications as app_router
from app.services.jobs import process_jobs
from app.services.reminders import send_daily_reminders
from app.services.search import SearchHit, SearchProvider
from app.services.timeutil import today_local
from tests.test_baseline_flow import TEST_DB, db

pytestmark = pytest.mark.skipif(not TEST_DB.endswith("_test"),
                                reason="set TEST_DATABASE_URL to a database whose name ends with _test")
run = asyncio.run
TODAY = today_local()

SYL = {"exam_name": "SSC CGL 2026", "exam_pattern": "100 MCQs, 60 minutes, 0.5 negative",
       "exam_date": None, "syllabus_basis": "web",
       "topics": [{"subject": "Quant", "name": "Percentages", "weight": 3, "subtopics": ["basics", "successive"]},
                  {"subject": "Quant", "name": "Geometry", "weight": 2},
                  {"subject": "Reasoning", "name": "Series", "weight": 1},
                  {"subject": "English", "name": "Grammar", "weight": 2}]}


class FakeLLM(LLMProvider):
    def __init__(self, replies=None):
        self.replies = list(replies or [json.dumps(SYL)])
        self.prompts = []

    async def complete_json(self, system, user):
        self.prompts.append(user)
        return self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class FakeSearch(SearchProvider):
    def __init__(self):
        self.queries = []

    async def search(self, query, *, max_results=5, include_domains=None, exclude_domains=None):
        self.queries.append(query)
        slug = str(len(self.queries))
        if include_domains == ["youtube.com"]:
            return [SearchHit("Full course playlist", f"https://www.youtube.com/playlist?list=PL{slug}", "videos")]
        return [SearchHit(f"Result {slug}", f"https://site{slug}.in/page", "snippet text"),
                SearchHit("dead", f"https://dead{slug}.in/x", ""),
                SearchHit("fb", "https://facebook.com/x", "")]


async def verifier(urls):
    return {u: "dead" not in u for u in urls}


async def seed(sf, **notice_kw):
    async with sf() as s:
        src = Source(url="https://ssc.gov.in/", label="SSC", type=SourceType.webpage, keywords=[])
        s.add(src)
        await s.flush()
        kw = dict(source_id=src.id, dedup_hash="h1", organization="Staff Selection Commission",
                  designation="Combined Graduate Level", notice_type=NoticeType.recruitment,
                  last_date=TODAY + timedelta(days=20))
        kw.update(notice_kw)
        n = Notice(**kw)
        s.add(n)
        s.add(AppSettings(id=1, notify_email="me@example.com", daily_reminders=True, check_hour=0))
        await s.commit()
        return n.id


async def client(sf, monkeypatch):
    async def override():
        async with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    monkeypatch.setattr(app_router, "kick_worker", lambda bg: None)    # tests run the worker explicitly
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    tok = (await c.post("/api/auth/login", json={"password": "test"})).json()["access_token"]
    c.headers["Authorization"] = f"Bearer {tok}"
    return c


def jobs(sf, llm=None, search=None, **kw):
    return process_jobs(sf, today=TODAY, llm=llm or FakeLLM(), search=search or FakeSearch(), fetcher=object(),
                        verifier=verifier, log=lambda m: None, **kw)


def test_apply_research_plan_end_to_end(monkeypatch):
    async def go():
        async with db() as sf:
            nid = await seed(sf)
            c = await client(sf, monkeypatch)
            r = await c.post("/api/applications", json={"notice_id": nid, "daily_hours": 3})
            assert r.status_code == 201, r.text
            aid = r.json()["id"]
            assert r.json()["status"] == "queued" and r.json()["language"] == "English"
            assert (await c.post("/api/applications", json={"notice_id": nid})).status_code == 409

            search = FakeSearch()
            js = await jobs(sf, search=search)
            assert js.done == 1 and not js.errors

            d = (await c.get(f"/api/applications/{aid}")).json()
            assert d["status"] == "ready" and d["exam_name"] == "SSC CGL 2026"
            assert d["exam_date_is_estimated"] is True                        # notice has no exam date
            assert d["exam_date"] == (TODAY + timedelta(days=80)).isoformat()  # last date + 60
            urls = {x["url"] for x in d["resources"]}
            assert all("dead" not in u and "facebook" not in u for u in urls)  # dead + blocked dropped
            assert any(x["type"] == "video" for x in d["resources"]) and all(x["verified"] for x in d["resources"])
            assert d["plan"][0]["plan_date"] == TODAY.isoformat()
            assert {p["topic"] for p in d["plan"] if p["task_type"] == "learn"} == {"Percentages", "Geometry", "Series", "Grammar"}
            assert any(p["resource_ids"] for p in d["plan"])
            assert d["syllabus"]["exam_pattern"].startswith("100 MCQs") and d["jobs_pending"] == 0
            assert len(search.queries) <= 8

            lst = (await c.get("/api/applications")).json()
            assert lst[0]["progress"]["total"] == len(d["plan"]) and len(lst[0]["today"]) >= 1
            assert (await c.get("/api/applications/by-notice", params={"ids": f"{nid},999"})).json() == {str(nid): aid}

            item = d["plan"][0]["id"]
            r = await c.patch(f"/api/applications/plan-items/{item}", json={"done": True})
            assert r.json()["done"] is True
            today = (await c.get("/api/applications/today")).json()
            assert today[0]["exam_name"] == "SSC CGL 2026"

            assert (await c.delete(f"/api/applications/{aid}")).status_code == 204
            async with sf() as s:
                assert await s.scalar(select(func.count()).select_from(StudyPlanItem)) == 0
            app.dependency_overrides.clear()
    run(go())


def test_official_exam_date_and_pdf_syllabus(monkeypatch):
    exam = TODAY + timedelta(days=45)

    class PdfFetcher:
        async def fetch(self, url):
            from app.services.fetcher import FetchedContent
            t = "General instructions... SYLLABUS: Quantitative aptitude: percentages ..."
            return FetchedContent(url, url, "pdf", t, [], "h", "httpx")

    async def go():
        async with db() as sf:
            nid = await seed(sf, exam_date=exam, notification_pdf_url="https://ssc.gov.in/n.pdf")
            async with sf() as s:
                s.add(Application(notice_id=nid, applied_on=TODAY, daily_hours=2, language="Hindi"))
                await s.flush()
                s.add(Job(type="research_application", payload={"application_id": 1}))
                await s.commit()
            llm, search = FakeLLM(), FakeSearch()
            js = await process_jobs(sf, today=TODAY, llm=llm, search=search, fetcher=PdfFetcher(),
                                    verifier=None, log=lambda m: None)
            assert js.done == 1
            assert "SYLLABUS: Quantitative" in llm.prompts[0]
            assert any("in Hindi" in q for q in search.queries)
            async with sf() as s:
                a = await s.get(Application, 1)
                assert a.exam_date == exam and not a.exam_date_is_estimated
                assert (await s.get(Notice, nid)).syllabus_text.startswith("General")
                last = await s.scalar(select(func.max(StudyPlanItem.plan_date)))
                assert last == exam - timedelta(days=1)
    run(go())


def test_failures_retry_then_fail():
    async def go():
        async with db() as sf:
            nid = await seed(sf)
            async with sf() as s:
                s.add(Application(notice_id=nid, applied_on=TODAY, daily_hours=2, language="English"))
                await s.flush()
                s.add(Job(type="research_application", payload={"application_id": 1}))
                await s.commit()
            bad = FakeLLM(["not json"])
            js = await jobs(sf, llm=bad, max_attempts=2)
            assert js.retried == 1 and js.failed == 0
            async with sf() as s:
                assert (await s.get(Application, 1)).status == ApplicationStatus.queued
            js = await jobs(sf, llm=bad, max_attempts=2)
            assert js.failed == 1
            async with sf() as s:
                a, j = await s.get(Application, 1), await s.scalar(select(Job))
                assert a.status == ApplicationStatus.failed and "validation" in a.error
                assert j.status == JobStatus.failed and j.attempts == 2
            # a failed RE-research keeps an existing plan usable
            for llm in (FakeLLM(), bad):
                async with sf() as s:
                    s.add(Job(type="research_application", payload={"application_id": 1}))
                    await s.commit()
                await jobs(sf, llm=llm, max_attempts=1)
            async with sf() as s:
                a = await s.get(Application, 1)
                assert a.status == ApplicationStatus.ready and a.error
    run(go())


def test_exam_date_change_replans_and_keeps_progress(monkeypatch):
    async def go():
        async with db() as sf:
            nid = await seed(sf)
            c = await client(sf, monkeypatch)
            aid = (await c.post("/api/applications", json={"notice_id": nid})).json()["id"]
            await jobs(sf)
            async with sf() as s:
                first = await s.scalar(select(StudyPlanItem).where(StudyPlanItem.task_type == TaskType.learn)
                                       .order_by(StudyPlanItem.plan_date))
                # pretend yesterday's item was done
                first.plan_date, first.done = TODAY - timedelta(days=1), True
                res_before = await s.scalar(select(func.count()).select_from(Resource))
                # the daily check found the official exam date (what persist.py does)
                (await s.get(Notice, nid)).exam_date = TODAY + timedelta(days=30)
                s.add(Job(type="regenerate_plan", payload={"application_id": aid, "reason": "exam_date_changed"}))
                await s.commit()
            llm = FakeLLM()
            js = await jobs(sf, llm=llm)
            assert js.done == 1 and llm.prompts == []                         # re-plan needs no LLM
            async with sf() as s:
                a = await s.get(Application, aid)
                assert a.exam_date == TODAY + timedelta(days=30) and not a.exam_date_is_estimated
                assert await s.scalar(select(func.count()).select_from(Resource)) == res_before
                assert await s.scalar(select(func.max(StudyPlanItem.plan_date))) == TODAY + timedelta(days=29)
                assert await s.scalar(select(func.count()).select_from(StudyPlanItem).where(StudyPlanItem.done)) == 1

            # user overrides exam date + hours through the API
            r = await c.patch(f"/api/applications/{aid}", json={"exam_date": (TODAY + timedelta(days=15)).isoformat(),
                                                                "daily_hours": 5})
            assert r.status_code == 200
            assert (await c.patch(f"/api/applications/{aid}", json={"exam_date": TODAY.isoformat()})).status_code == 422
            await jobs(sf)
            d = (await c.get(f"/api/applications/{aid}")).json()
            assert d["exam_date"] == (TODAY + timedelta(days=15)).isoformat() and d["daily_hours"] == 5
            assert max(p["plan_date"] for p in d["plan"]) == (TODAY + timedelta(days=14)).isoformat()
            app.dependency_overrides.clear()
    run(go())


class Mail(EmailSender):
    def __init__(self):
        self.sent = []

    async def send(self, to, subject, text, html, idempotency_key=None):
        self.sent.append((subject, text, idempotency_key))


def test_daily_reminder_once_per_day():
    async def go():
        async with db() as sf:
            nid = await seed(sf)
            async with sf() as s:
                s.add(Application(notice_id=nid, applied_on=TODAY, daily_hours=2, language="English"))
                await s.flush()
                s.add(Job(type="research_application", payload={"application_id": 1}))
                await s.commit()
            await jobs(sf)
            mail = Mail()
            now = datetime.now(timezone.utc)
            async with sf() as s:
                st = await s.get(AppSettings, 1)
            r = await send_daily_reminders(sf, st, today=TODAY, now_local=now, email_sender_factory=lambda: mail,
                                           dashboard_url="https://dash", log=lambda m: None)
            assert r.sent and len(mail.sent) == 1
            subject, text, key = mail.sent[0]
            assert subject.startswith("Study plan for") and "SSC CGL 2026" in text and "https://dash/applications" in text
            r = await send_daily_reminders(sf, st, today=TODAY, now_local=now, email_sender_factory=lambda: mail,
                                           log=lambda m: None)
            assert not r.sent and len(mail.sent) == 1                       # ledger: once per day
            st.daily_reminders = False
            r = await send_daily_reminders(sf, st, today=TODAY + timedelta(days=1), now_local=now,
                                           email_sender_factory=lambda: mail, log=lambda m: None)
            assert r.reason == "daily reminders are off"
    run(go())


def test_auth_required():
    async def go():
        async with db() as sf:
            async def override():
                async with sf() as s:
                    yield s
            app.dependency_overrides[get_session] = override
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
                assert (await c.get("/api/applications")).status_code == 401
            app.dependency_overrides.clear()
    run(go())
