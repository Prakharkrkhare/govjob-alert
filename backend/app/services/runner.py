"""The daily run: check sources -> persist/dedup -> notify. Used by run_checks.py (Render cron)."""
from collections import Counter
from collections.abc import Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.config import get_config
from app.db import SessionLocal
from app.llm import get_llm
from app.llm.base import LLMProvider
from app.models import RunLog, Source
from app.notify import get_email_sender
from app.notify.base import EmailSender
from app.notify.telegram import TelegramSender
from app.services.fetcher import Fetcher
from app.services.notifier import NotifySummary, run_notifications
from app.services.persist import persist_result
from app.services.pipeline import CheckResult, SourceInput, check_many
from app.services.settings_store import get_or_create_settings

LOCK_KEY = 727_301
_CAP = 200   # cap list sizes stored in run_logs.details


@dataclass
class RunSummary:
    ran_checks: bool = False
    reason: str | None = None
    run_log_id: int | None = None
    sources_checked: int = 0
    ok: int = 0
    unchanged: int = 0
    failed: int = 0
    skipped: int = 0
    new_notices: int = 0
    exam_date_updates: int = 0
    notify: NotifySummary | None = None


def is_due(now_local: datetime, check_hour: int, last_run_local_date: date | None) -> bool:
    """Run once per local day, at the first invocation at/after check_hour (hourly cron is fine)."""
    if now_local.hour < check_hour:
        return False
    return last_run_local_date is None or last_run_local_date < now_local.date()


async def run_checks(
    *, force: bool = False, ignore_hash: bool = False, notify_only: bool = False,
    source_ids: list[int] | None = None, limit: int | None = None,
    session_factory: async_sessionmaker = SessionLocal,
    fetcher: Fetcher | None = None, llm: LLMProvider | None = None,
    sender: EmailSender | None = None, tg_sender: TelegramSender | None = None, now: datetime | None = None,
    send_interval: float = 0.6, log: Callable[[str], None] = print,
) -> RunSummary:
    summary = RunSummary()
    cfg = get_config()
    tz = ZoneInfo(cfg.timezone)
    clock = (lambda: now) if now else (lambda: datetime.now(timezone.utc))
    started = clock()

    # One run at a time (overlapping cron invocations, manual runs...). Session-level advisory lock.
    async with session_factory() as lock_session:
        conn = await lock_session.connection(execution_options={"isolation_level": "AUTOCOMMIT"})
        got = (await conn.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": LOCK_KEY})).scalar()
        if not got:
            summary.reason = "another run is in progress"
            return summary
        try:
            async with session_factory() as s:
                st = await get_or_create_settings(s)
                last_done = await s.scalar(select(func.max(RunLog.finished_at)))
            last_local = last_done.astimezone(tz).date() if last_done else None
            due = not notify_only and (force or is_due(started.astimezone(tz), st.check_hour, last_local))

            if due:
                await _check_phase(session_factory, summary, started=started, clock=clock,
                                   ignore_hash=ignore_hash, source_ids=source_ids, limit=limit,
                                   fetcher=fetcher, llm=llm, log=log)
            else:
                summary.reason = ("notify-only" if notify_only else
                                  f"not due (check_hour={st.check_hour} IST, already ran today or too early)")

            async with session_factory() as s:
                st = await get_or_create_settings(s)
            summary.notify = await run_notifications(
                session_factory, st, (lambda: sender) if sender else get_email_sender,
                today=clock().astimezone(tz).date(), now=clock(), send_interval=send_interval,
                dashboard_url=cfg.dashboard_url, log=log,
                tg_sender_factory=(lambda: tg_sender) if tg_sender else None)
            return summary
        finally:
            await conn.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": LOCK_KEY})


async def _check_phase(session_factory, summary: RunSummary, *, started, clock, ignore_hash, source_ids,
                       limit, fetcher, llm, log) -> None:
    cfg = get_config()
    async with session_factory() as s:
        stmt = select(Source)
        stmt = stmt.where(Source.id.in_(source_ids)) if source_ids else stmt.where(Source.active.is_(True))
        stmt = stmt.order_by(Source.last_checked_at.asc().nulls_first(), Source.id)
        if limit:
            stmt = stmt.limit(limit)
        inputs = [SourceInput.from_orm(x) for x in (await s.scalars(stmt)).all()]
        run_log = RunLog(started_at=started)
        s.add(run_log)
        await s.commit()
        run_id = run_log.id
    summary.ran_checks, summary.run_log_id = True, run_id
    log(f"run #{run_id}: checking {len(inputs)} source(s)")

    stats: Counter = Counter()
    failed: list[dict] = []
    new_ids: list[int] = []
    exam_updates: list[int] = []
    persist_errors: list[dict] = []

    async def on_result(r: CheckResult) -> None:
        try:
            out = await persist_result(session_factory, r, now=started)
        except Exception as e:  # one bad write must not abort the other sources
            stats["persist_error"] += 1
            persist_errors.append({"source_id": r.source_id, "error": f"{type(e).__name__}: {e}"[:300]})
            return
        stats["skipped" if r.status is None else r.status.value] += 1
        if r.status is not None and r.status.value == "failed":
            failed.append({"source_id": r.source_id, "url": r.url, "error": r.error})
        new_ids.extend(out.new_ids)
        exam_updates.extend(out.exam_updated)

    fatal: str | None = None
    try:
        if inputs:
            async with AsyncExitStack() as stack:
                f = fetcher or await stack.enter_async_context(Fetcher.from_config())
                l = llm or await stack.enter_async_context(get_llm())
                await check_many(
                    inputs, f, l, concurrency=cfg.fetch_concurrency, llm_concurrency=cfg.llm_concurrency,
                    force=ignore_hash, max_chars=cfg.max_content_chars, on_result=on_result)
    except Exception as e:
        fatal = f"{type(e).__name__}: {e}"[:500]
        raise
    finally:
        async with session_factory() as s:
            row = await s.get(RunLog, run_id)
            row.finished_at = clock() if fatal is None else None   # unfinished runs don't count as "done today"
            row.sources_checked = stats["ok"] + stats["unchanged"] + stats["failed"]
            row.new_notices = len(new_ids)
            row.failures = stats["failed"]
            row.details = {
                "ok": stats["ok"], "unchanged": stats["unchanged"], "skipped": stats["skipped"],
                "failed": failed[:_CAP], "new_notice_ids": new_ids[:_CAP * 2],
                "exam_date_updates": exam_updates[:_CAP], "persist_errors": persist_errors[:_CAP],
                "fatal": fatal,
            }
            await s.commit()
    summary.sources_checked = stats["ok"] + stats["unchanged"] + stats["failed"]
    summary.ok, summary.unchanged = stats["ok"], stats["unchanged"]
    summary.failed, summary.skipped = stats["failed"], stats["skipped"]
    summary.new_notices, summary.exam_date_updates = len(new_ids), len(exam_updates)
