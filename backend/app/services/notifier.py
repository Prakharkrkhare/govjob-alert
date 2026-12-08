"""Alerts. Three paths:
  1. baseline digests  - first successful check of a source: ONE digest of currently-open notices
  2. pending alerts    - notices inserted by later checks (new dedup hash) + leftovers from failed sends
  3. re-send current   - the baseline digest again, on demand
"""
import asyncio
import hashlib
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.enums import NoticeType, SourceStatus
from app.models import AppSettings, Notice, Source
from app.notify.base import EmailSender, NotifyError
from app.notify.channels import Channel, build_channels, send_all
from app.notify.ledger import Ledger
from app.services.baseline import dashboard_link, select_digest
from app.services.messages import DigestMeta, NoticeView

DIGEST_CHUNK = 15              # max notices per "new openings" digest
MAX_CONSECUTIVE_FAILURES = 3   # stop hammering a provider that is down; the rest retries next run
PENDING_MAX_AGE_DAYS = 7       # never alert about a notice discovered more than a week ago


@dataclass
class NotifySummary:
    sent: int = 0                 # notices delivered via pending alerts
    messages: int = 0             # digests delivered (baseline + pending)
    failed: int = 0               # notices left unsent after a delivery failure
    not_configured: int = 0       # nothing could be sent because no channel is usable -> left pending
    baseline_done: int = 0        # sources whose baseline completed this run
    baseline_digests: int = 0     # of which sent a digest
    baseline_failed: int = 0      # sources whose digest failed (baseline_done stays false)
    channel_problems: int = 0     # configured channels that could not be built (missing credentials...)
    errors: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def make_batches(items: list, digest: bool, chunk: int = DIGEST_CHUNK) -> list[list]:
    if not digest:
        return [[x] for x in items]
    return [items[i:i + chunk] for i in range(0, len(items), chunk)]


def _key(kind: str, ids: list[int], scope: int | None = None) -> str:
    h = hashlib.sha256(",".join(map(str, sorted(ids))).encode()).hexdigest()[:32]
    return f"govjob-{kind}-{scope if scope is not None else 'x'}-{h}"


# ---------------------------------------------------------------- 1. baseline

async def process_baselines(
    session_factory: async_sessionmaker, channels: list[Channel], ledger: Ledger, summary: NotifySummary, *,
    today: date, now: datetime, send_interval: float, dashboard_url: str | None, log: Callable[[str], None],
) -> None:
    """Driven by DB state, not by this run's check results: a source whose first digest failed is retried on
    every later run (even when its page is unchanged, or when the daily check is not due)."""
    async with session_factory() as s:
        ids = list((await s.scalars(
            select(Source.id).where(
                Source.baseline_done.is_(False),
                Source.last_status.in_([SourceStatus.ok, SourceStatus.unchanged]),   # latest check succeeded
            ).order_by(Source.id)
        )).all())

    consecutive, sent_any = 0, False
    for sid in ids:
        async with session_factory() as s:
            src = await s.get(Source, sid)
            if src is None or src.baseline_done:
                continue
            notices = list((await s.scalars(select(Notice).where(Notice.source_id == sid))).all())
            shown, more = ([], 0) if src.baseline_silent else select_digest(notices, today)

            if shown:
                if not channels:
                    summary.not_configured += 1
                    continue                              # stays open until a channel exists
                if sent_any and send_interval:
                    await asyncio.sleep(send_interval)
                sent_any = True
                meta = DigestMeta("baseline", src.label, more, dashboard_link(dashboard_url, src.id))
                errors = await send_all(channels, [NoticeView.from_notice(n, src.url) for n in shown], meta,
                                        _key("baseline", [n.id for n in shown], src.id), ledger)
                if errors:
                    summary.baseline_failed += 1
                    summary.errors += errors
                    consecutive += 1
                    log(f"baseline: digest for source {sid} failed ({'; '.join(errors)}); will retry next run")
                    if consecutive >= MAX_CONSECUTIVE_FAILURES:
                        log("baseline: giving up for this run after repeated failures")
                        break
                    continue
                consecutive = 0
                summary.baseline_digests += 1
                summary.messages += 1

            # Reached only after a successful send (or when there was nothing to send / silent import).
            shown_ids = {n.id for n in shown}
            skipped_ids = [n.id for n in notices if n.id not in shown_ids]
            if shown_ids:
                await s.execute(update(Notice).where(Notice.id.in_(shown_ids))
                                .values(notified_at=now, baseline_skipped=False))
            if skipped_ids:
                await s.execute(update(Notice).where(Notice.id.in_(skipped_ids)).values(baseline_skipped=True))
            src.baseline_done = True
            await s.commit()
            summary.baseline_done += 1


# ---------------------------------------------------------------- 2. pending alerts

async def send_pending(
    session_factory: async_sessionmaker, st: AppSettings, channels: list[Channel], ledger: Ledger,
    summary: NotifySummary, *,
    today: date, now: datetime, send_interval: float, log: Callable[[str], None], dashboard_url: str | None = None,
) -> None:
    async with session_factory() as s:
        rows = (await s.execute(
            select(Notice, Source.url).outerjoin(Source, Source.id == Notice.source_id)
            .where(
                Notice.notified_at.is_(None),
                Notice.baseline_skipped.is_(False),
                Notice.created_at >= now - timedelta(days=PENDING_MAX_AGE_DAYS),
                or_(Notice.last_date.is_(None), Notice.last_date >= today),      # deadline passed -> not an opening
                or_(Notice.source_id.is_(None), Source.baseline_done.is_(True)),  # baseline owns the rest
            ).order_by(Notice.created_at, Notice.id)
        )).all()

        recruit = [(n, u) for n, u in rows if n.notice_type == NoticeType.recruitment]
        others = [(n, u) for n, u in rows if n.notice_type != NoticeType.recruitment] if st.notify_other_types else []
        if not (recruit or others):
            return
        if not channels:
            summary.not_configured += len(recruit) + len(others)
            log(f"notify: {len(recruit) + len(others)} notice(s) pending but no channel is usable")
            return

        plan = [("new", b) for b in make_batches(recruit, st.digest_mode)] + \
               [("other", b) for b in make_batches(others, True)]
        consecutive = 0
        for i, (kind, batch) in enumerate(plan):
            if i and send_interval:
                await asyncio.sleep(send_interval)
            ids = [n.id for n, _ in batch]
            errors = await send_all(channels, [NoticeView.from_notice(n, u) for n, u in batch],
                                    DigestMeta(kind, dashboard_url=dashboard_url), _key(kind, ids), ledger)     # type: ignore[arg-type]
            if errors:
                summary.failed += len(batch)
                summary.errors += errors
                consecutive += 1
                log(f"notify: send failed ({'; '.join(errors)}); {len(batch)} notice(s) stay pending")
                if consecutive >= MAX_CONSECUTIVE_FAILURES:
                    summary.failed += sum(len(b) for _, b in plan[i + 1:])
                    log("notify: giving up for this run after repeated failures")
                    break
                continue
            consecutive = 0
            # Only after a successful send is the notice marked as notified.
            await s.execute(update(Notice).where(Notice.id.in_(ids)).values(notified_at=now))
            await s.commit()
            summary.sent += len(batch)
            summary.messages += 1


async def run_notifications(
    session_factory: async_sessionmaker, st: AppSettings, sender_factory: Callable[[], EmailSender], *,
    today: date, now: datetime, send_interval: float = 0.6, dashboard_url: str | None = None,
    log: Callable[[str], None] = print, tg_sender_factory: Callable | None = None,
) -> NotifySummary:
    summary = NotifySummary()
    channels, problems = build_channels(st, sender_factory, tg_sender_factory)
    summary.errors += problems
    summary.channel_problems = len(problems)
    ledger = Ledger(session_factory)
    for p in problems:
        log(f"notify: {p}")
    try:
        await process_baselines(session_factory, channels, ledger, summary, today=today, now=now,
                                send_interval=send_interval, dashboard_url=dashboard_url, log=log)
        await send_pending(session_factory, st, channels, ledger, summary, today=today, now=now,
                           send_interval=send_interval, log=log, dashboard_url=dashboard_url)
    finally:
        for ch in channels:
            await ch.aclose()
    return summary


# ---------------------------------------------------------------- 3. re-send current openings

async def send_current_openings(session: AsyncSession, src: Source, channels: list[Channel], *,
                                today: date, dashboard_url: str | None) -> dict:
    """Repeat the baseline digest on demand. Changes no flags; no idempotency key (a repeat is intended)."""
    notices = list((await session.scalars(select(Notice).where(Notice.source_id == src.id))).all())
    shown, more = select_digest(notices, today)
    if not shown:
        return {"sent": False, "shown": 0, "more": 0}
    meta = DigestMeta("baseline", src.label, more, dashboard_link(dashboard_url, src.id))
    errors = await send_all(channels, [NoticeView.from_notice(n, src.url) for n in shown], meta, None)
    if errors:
        raise NotifyError("; ".join(errors))
    return {"sent": True, "shown": len(shown), "more": more}
