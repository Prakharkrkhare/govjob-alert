"""Dashboard endpoints (stats, notices, facets, runs) against Postgres. Same _test database rules as the others."""
import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.db import get_session
from app.enums import NoticeType, SourceStatus, SourceType
from app.main import app
from app.models import Notice, RunLog, Source
from app.services.timeutil import today_local
from tests.test_baseline_flow import TEST_DB, db

pytestmark = pytest.mark.skipif(not TEST_DB.endswith("_test"),
                                reason="set TEST_DATABASE_URL to a database whose name ends with _test")
run = asyncio.run
TODAY = today_local()


def d(days):
    return TODAY + timedelta(days=days)


async def seed(sf):
    async with sf() as s:
        a = Source(url="https://a.gov.in/", label="Source A", type=SourceType.webpage, keywords=[], active=True)
        b = Source(url="https://b.gov.in/", label="Source B", type=SourceType.webpage, keywords=[], active=False,
                   consecutive_failures=3, last_status=SourceStatus.failed)
        s.add_all([a, b])
        await s.flush()

        def n(i, org, **kw):
            base = dict(source_id=a.id, dedup_hash=f"h{i}", organization=org, designation="Clerk", notice_type=NoticeType.recruitment)
            base.update(kw)
            return Notice(**base)

        s.add_all([
            n(1, "Railway Recruitment Board", region="All India", last_date=d(3)),
            n(2, "Staff Selection Commission", region="Delhi", last_date=d(20)),
            n(3, "Old Org", region="Kerala", last_date=d(-1)),
            n(4, "Result Org", region="Goa", last_date=d(5), notice_type=NoticeType.result, source_id=b.id),
            n(5, "Railway Recruitment Cell", region="South Western Railway (SWR), South Central Railway (SCR)", last_date=None),
        ])
        s.add(RunLog(started_at=datetime.now(timezone.utc), finished_at=datetime.now(timezone.utc),
                     sources_checked=2, new_notices=5, failures=1, details={"failed": [{"url": "https://b.gov.in/"}]}))
        await s.commit()
        return a.id, b.id


async def client(sf):
    async def override():
        async with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    c = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    tok = (await c.post("/api/auth/login", json={"password": "test"})).json()["access_token"]
    c.headers["Authorization"] = f"Bearer {tok}"
    return c


def test_endpoints_require_login():
    async def go():
        async with db() as sf:
            async def override():
                async with sf() as s:
                    yield s
            app.dependency_overrides[get_session] = override
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
                for path in ("/api/stats", "/api/notices", "/api/notices/facets", "/api/runs"):
                    assert (await c.get(path)).status_code == 401
            app.dependency_overrides.clear()
    run(go())


def test_stats():
    async def go():
        async with db() as sf:
            await seed(sf)
            c = await client(sf)
            r = (await c.get("/api/stats")).json()
            assert r["sources"] == {"total": 2, "active": 1, "paused": 1, "failing": 1}
            # recruitment notices only: closing in 3 days, in 20 days -> open=2; only the 3-day one closes within 7 days
            assert r["notices"] == {"total": 5, "open": 2, "closing_7d": 1, "new_7d": 4}
            assert r["last_run"]["failures"] == 1 and r["check_hour"] == 8 and r["timezone"] == "Asia/Kolkata"
            await c.aclose()
            app.dependency_overrides.clear()
    run(go())


def test_notice_filters_sorting_and_paging():
    async def go():
        async with db() as sf:
            a_id, b_id = await seed(sf)
            c = await client(sf)

            async def get(**params):
                r = await c.get("/api/notices", params=params)
                assert r.status_code == 200, r.text
                return r.json()

            assert (await get())["total"] == 5
            assert {i["organization"] for i in (await get(closing_within_days=7))["items"]} == {
                "Railway Recruitment Board", "Result Org"}                          # any type unless filtered
            assert [i["organization"] for i in (await get(closing_within_days=7, type="recruitment"))["items"]] == [
                "Railway Recruitment Board"]
            assert {i["organization"] for i in (await get(closing_within_days=30))["items"]} == {
                "Railway Recruitment Board", "Staff Selection Commission", "Result Org"}
            assert (await get(open_only=True))["total"] == 4                      # excludes only the closed one
            assert (await get(region="swr"))["total"] == 1                         # matches inside "SWR, SCR"
            assert (await get(organization="railway"))["total"] == 2
            assert (await get(q="staff"))["total"] == 1
            assert (await get(type="result"))["total"] == 1
            assert (await get(source_id=b_id))["total"] == 1
            first = (await get(source_id=a_id, sort="last_date", order="asc"))["items"][0]
            assert first["organization"] == "Old Org" and first["source_label"] == "Source A"
            p = await get(page_size=2, page=3)
            assert p["total"] == 5 and len(p["items"]) == 1
            assert (await c.get("/api/notices", params={"closing_within_days": 999})).status_code == 422
            await c.aclose()
            app.dependency_overrides.clear()
    run(go())


def test_facets_and_runs():
    async def go():
        async with db() as sf:
            await seed(sf)
            c = await client(sf)
            f = (await c.get("/api/notices/facets")).json()
            assert {x["value"] for x in f["regions"]} >= {"All India", "Delhi", "Kerala"}
            assert f["organizations"][0]["count"] >= 1
            runs = (await c.get("/api/runs")).json()
            assert runs["total"] == 1 and runs["items"][0]["details"]["failed"][0]["url"] == "https://b.gov.in/"
            assert (await c.get(f"/api/runs/{runs['items'][0]['id']}")).status_code == 200
            assert (await c.get("/api/runs/999")).status_code == 404
            await c.aclose()
            app.dependency_overrides.clear()
    run(go())
