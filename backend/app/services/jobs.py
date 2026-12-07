"""Tiny Postgres job queue (no Redis needed).

Job types
  research_application  {"application_id"}            full research + plan (on "I applied", or "re-research")
  regenerate_plan       {"application_id", "reason"}  re-plan from today (exam date / daily hours changed)

Workers claim with FOR UPDATE SKIP LOCKED, so the API's background task and the hourly cron can never run the
same job twice. A job stuck in "running" for STALE_MINUTES (crashed process) is picked up again.
"""
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import get_config
from app.enums import ApplicationStatus, JobStatus
from app.models import Application, Job

STALE_MINUTES = 30
RESEARCH = "research_application"
REPLAN = "regenerate_plan"


@dataclass
class JobSummary:
    done: int = 0
    retried: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)


def enqueue(s: AsyncSession, type_: str, payload: dict) -> Job:
    job = Job(type=type_, payload=payload)
    s.add(job)
    return job


async def claim_next(session_factory: async_sessionmaker, now: datetime, exclude: list[int] | None = None) -> Job | None:
    """`exclude`: jobs that already failed in this run - a retry waits for the next run (simple backoff)."""
    async with session_factory() as s:
        row = (await s.execute(text("""
            UPDATE jobs SET status = 'running', started_at = :now, attempts = attempts + 1
            WHERE id = (
                SELECT id FROM jobs
                WHERE (status = 'queued' OR (status = 'running' AND started_at < :stale))
                  AND NOT (id = ANY(:exclude))
                ORDER BY created_at, id
                FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING id"""), {"now": now, "stale": now - timedelta(minutes=STALE_MINUTES),
                                    "exclude": list(exclude or [])})).first()
        await s.commit()
        if row is None:
            return None
        return await s.get(Job, row[0])


async def process_jobs(
    session_factory: async_sessionmaker, *, max_jobs: int = 20, today: date | None = None,
    llm=None, search=None, fetcher=None, verifier="default", log: Callable[[str], None] = print,
    max_attempts: int | None = None,
) -> JobSummary:
    """Run queued jobs. Expensive clients (LLM, search, fetcher) are only built if a research job appears."""
    from app.services import research as R
    from app.services.timeutil import today_local

    cfg = get_config()
    max_attempts = max_attempts or cfg.job_max_attempts
    today = today or today_local()
    summary = JobSummary()
    async with AsyncExitStack() as stack:
        clients: dict = {}

        async def get_clients():
            if not clients:
                from app.llm import get_llm
                from app.services.fetcher import Fetcher
                from app.services.search import get_search
                clients["llm"] = llm or await stack.enter_async_context(get_llm())
                clients["search"] = search or await stack.enter_async_context(get_search())
                clients["fetcher"] = fetcher or await stack.enter_async_context(Fetcher.from_config())
            return clients

        tried: list[int] = []
        for _ in range(max_jobs):
            job = await claim_next(session_factory, datetime.now(timezone.utc), tried)
            if job is None:
                break
            tried.append(job.id)
            app_id = (job.payload or {}).get("application_id")
            try:
                if job.type == REPLAN:
                    ok = await R.regenerate_plan(session_factory, app_id, today=today, log=log)
                    if not ok:
                        job.type = RESEARCH            # no syllabus yet: do the full thing
                if job.type == RESEARCH:
                    c = await get_clients()
                    await R.research_application(
                        session_factory, app_id, llm=c["llm"], search=c["search"], fetcher=c["fetcher"], today=today,
                        verifier=(R.http_verifier if cfg.verify_resource_links else None) if verifier == "default" else verifier,
                        max_searches=cfg.research_max_searches, log=log)
                elif job.type != REPLAN:
                    raise ValueError(f"unknown job type {job.type!r}")
            except Exception as e:
                err = f"{type(e).__name__}: {e}"[:500]
                final = job.attempts >= max_attempts
                async with session_factory() as s:
                    j = await s.get(Job, job.id)
                    j.status = JobStatus.failed if final else JobStatus.queued
                    j.last_error = err
                    j.finished_at = datetime.now(timezone.utc) if final else None
                    app = await s.get(Application, app_id) if app_id else None
                    if app is not None:
                        if app.plan_generated_at is not None:
                            app.status = ApplicationStatus.ready      # keep the existing plan usable
                        else:
                            app.status = ApplicationStatus.failed if final else ApplicationStatus.queued
                        app.error = err
                    await s.commit()
                summary.failed += final
                summary.retried += not final
                summary.errors.append(f"job {job.id} ({job.type}): {err}")
                log(f"job {job.id} {'failed' if final else 'will retry'}: {err}")
                continue
            async with session_factory() as s:
                j = await s.get(Job, job.id)
                j.type, j.status, j.finished_at, j.last_error = job.type, JobStatus.done, datetime.now(timezone.utc), None
                await s.commit()
            summary.done += 1
    return summary


async def pending_job_ids(session_factory: async_sessionmaker) -> list[int]:
    async with session_factory() as s:
        return list((await s.scalars(select(Job.id).where(Job.status == JobStatus.queued))).all())
