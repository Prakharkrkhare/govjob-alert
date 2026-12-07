"""Entry point for the Render cron job:   python run_checks.py

Schedule it HOURLY. Each invocation (a) runs the daily check if it is due (first run at/after the
configured check hour, IST, once per day), (b) sends/retries alerts: first-check digests that failed,
and new notices that have not been delivered yet, (c) runs queued study-plan jobs (research / re-plan after an
exam-date change) and (d) sends the daily study reminder when it is enabled.
"""
import argparse
import asyncio
import sys

from app.services.runner import run_checks


async def after_checks(no_jobs: bool, no_reminders: bool) -> int:
    """Jobs + reminders. Returns the number of problems (for the exit code)."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.config import get_config
    from app.db import SessionLocal
    from app.notify import get_email_sender
    from app.services.jobs import process_jobs
    from app.services.reminders import send_daily_reminders
    from app.services.settings_store import get_or_create_settings

    problems = 0
    if not no_jobs:
        js = await process_jobs(SessionLocal)
        if js.done or js.retried or js.failed:
            print(f"jobs: {js.done} done, {js.retried} will retry, {js.failed} failed")
        for e in js.errors[:5]:
            print(f"  job error: {e}")
        problems += js.failed
    if not no_reminders:
        cfg = get_config()
        now = datetime.now(ZoneInfo(cfg.timezone))
        async with SessionLocal() as s:
            st = await get_or_create_settings(s)
        r = await send_daily_reminders(SessionLocal, st, today=now.date(), now_local=now,
                                       email_sender_factory=get_email_sender, dashboard_url=cfg.dashboard_url)
        if r.sent or r.errors:
            print(f"reminder: {'sent' if r.sent else 'not sent'} ({r.items} task(s)) {r.reason or ''}".rstrip())
        for e in r.errors or []:
            print(f"  reminder error: {e}")
        problems += bool(r.errors and not r.sent)
    return problems


def main() -> int:
    p = argparse.ArgumentParser(description="GovJob Alert daily run")
    p.add_argument("--force", action="store_true", help="run now even if not due")
    p.add_argument("--ignore-hash", action="store_true", help="re-run the LLM even if page content is unchanged")
    p.add_argument("--notify-only", action="store_true", help="skip checking; only send pending alerts")
    p.add_argument("--source-id", type=int, action="append", help="limit to these source ids")
    p.add_argument("--limit", type=int, help="check at most N sources (oldest-checked first)")
    p.add_argument("--no-jobs", action="store_true", help="do not run queued study-plan jobs")
    p.add_argument("--no-reminders", action="store_true", help="do not send the daily study reminder")
    a = p.parse_args()

    async def _all():
        # ONE event loop for everything: the shared DB pool must not outlive its loop.
        from app.db import engine
        try:
            s = await run_checks(force=a.force, ignore_hash=a.ignore_hash, notify_only=a.notify_only,
                                 source_ids=a.source_id, limit=a.limit)
            _print_summary(s)
            return s, await after_checks(a.no_jobs, a.no_reminders)
        finally:
            await engine.dispose()

    s, extra = asyncio.run(_all())
    return 1 if (extra or (s.notify and (s.notify.failed or s.notify.baseline_failed or s.notify.channel_problems))) else 0


def _print_summary(s) -> None:
    if s.reason and not s.ran_checks:
        print(f"checks skipped: {s.reason}")
    if s.ran_checks:
        print(f"run #{s.run_log_id}: {s.sources_checked} checked "
              f"(ok={s.ok} unchanged={s.unchanged} failed={s.failed} skipped={s.skipped}); "
              f"{s.new_notices} new notice(s); {s.exam_date_updates} exam-date update(s)")
    if s.notify:
        n = s.notify
        print(f"notify: {n.messages} message(s); baseline: {n.baseline_done} source(s) done, "
              f"{n.baseline_digests} digest(s), {n.baseline_failed} failed; "
              f"alerts: {n.sent} notice(s) sent, {n.failed} failed, {n.not_configured} waiting for a channel")
        if n.channel_problems:
            print(f"  WARNING: {n.channel_problems} configured channel(s) unusable: " + "; ".join(n.errors[:3]))
        for e in n.errors[:5]:
            print(f"  error: {e}")


if __name__ == "__main__":
    sys.exit(main())
