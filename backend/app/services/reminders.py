"""Daily study reminder: today's plan items for every ready application, once per local day, after check_hour.
Enabled with settings.daily_reminders. Delivered to every configured channel (email and/or Telegram); the
delivery ledger makes it exactly-once per channel per day even though the cron runs hourly."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from html import escape

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.enums import ApplicationStatus, TaskType
from app.models import AppSettings, Application, Notice, StudyPlanItem
from app.notify.base import EmailSender, NotifyError
from app.notify.channels import build_channels
from app.notify.ledger import Ledger

ICON = {TaskType.learn: "📘", TaskType.revise: "🔁", TaskType.mock_test: "📝"}


@dataclass
class ReminderLine:
    exam: str
    days_left: int | None
    exam_estimated: bool
    topic: str
    task_type: TaskType
    description: str
    hours: float | None


@dataclass
class ReminderResult:
    sent: bool = False
    items: int = 0
    reason: str | None = None
    errors: list[str] | None = None


async def todays_lines(session_factory: async_sessionmaker, today: date) -> list[ReminderLine]:
    async with session_factory() as s:
        rows = (await s.execute(
            select(StudyPlanItem, Application, Notice)
            .join(Application, Application.id == StudyPlanItem.application_id)
            .join(Notice, Notice.id == Application.notice_id)
            .where(StudyPlanItem.plan_date == today, StudyPlanItem.done.is_(False),
                   Application.status == ApplicationStatus.ready)
            .order_by(Application.exam_date.asc().nulls_last(), Application.id, StudyPlanItem.id)
        )).all()
    return [ReminderLine(a.exam_name or n.designation or n.organization or f"Application {a.id}",
                         (a.exam_date - today).days if a.exam_date else None, a.exam_date_is_estimated,
                         i.topic, i.task_type, i.description, i.hours) for i, a, n in rows]


def format_reminder(lines: list[ReminderLine], today: date, dashboard_url: str | None) -> tuple[str, str, str, str]:
    """(subject, text, email html, telegram html)."""
    subject = f"Study plan for {today:%d %b}: {len(lines)} task{'s' if len(lines) != 1 else ''}"
    text_parts, html_parts, tg_parts = [subject, ""], [f"<h2>{escape(subject)}</h2>"], [f"<b>{escape(subject)}</b>"]
    current = None
    for ln in lines:
        if ln.exam != current:
            current = ln.exam
            left = "" if ln.days_left is None else f" - {ln.days_left} day{'s' if ln.days_left != 1 else ''} to exam" \
                + (" (estimated)" if ln.exam_estimated else "")
            text_parts.append(f"\n{ln.exam}{left}")
            html_parts.append(f"<h3>{escape(ln.exam)}{escape(left)}</h3>")
            tg_parts.append(f"\n<b>{escape(ln.exam)}</b>{escape(left)}")
        hrs = f" ({ln.hours:g} h)" if ln.hours else ""
        text_parts.append(f"  - {ln.topic}{hrs}: {ln.description}")
        html_parts.append(f"<p><b>{escape(ln.topic)}</b>{escape(hrs)}<br>{escape(ln.description)}</p>")
        tg_parts.append(f"{ICON.get(ln.task_type, '•')} <b>{escape(ln.topic)}</b>{escape(hrs)}\n{escape(ln.description)}")
    if dashboard_url:
        link = dashboard_url.rstrip("/") + "/applications"
        text_parts.append(f"\nMark tasks done: {link}")
        html_parts.append(f'<p><a href="{escape(link)}">Open your study plans</a></p>')
        tg_parts.append(f'\n<a href="{escape(link)}">Open your study plans</a>')
    return subject, "\n".join(text_parts), "\n".join(html_parts), "\n".join(tg_parts)


async def send_daily_reminders(
    session_factory: async_sessionmaker, st: AppSettings, *, today: date, now_local: datetime,
    email_sender_factory: Callable[[], EmailSender], tg_sender_factory=None, dashboard_url: str | None = None,
    log: Callable[[str], None] = print,
) -> ReminderResult:
    if not st.daily_reminders:
        return ReminderResult(reason="daily reminders are off")
    if now_local.hour < st.check_hour:
        return ReminderResult(reason="before check hour")
    lines = await todays_lines(session_factory, today)
    if not lines:
        return ReminderResult(reason="nothing planned today")
    channels, problems = build_channels(st, email_sender_factory, tg_sender_factory)
    if not channels:
        return ReminderResult(items=len(lines), reason="no usable channel", errors=problems)
    subject, text, html, tg = format_reminder(lines, today, dashboard_url)
    key, ledger, errors, sent = f"govjob-reminder-{today.isoformat()}", Ledger(session_factory), list(problems), False
    try:
        for ch in channels:
            if await ledger.done(key, ch.name):
                continue
            try:
                await ch.send_message(subject, text, html, tg, key, ledger)
                await ledger.mark(key, ch.name)
                sent = True
            except NotifyError as e:
                errors.append(f"{ch.name}: {e}")
    finally:
        for ch in channels:
            await ch.aclose()
    if sent:
        log(f"reminder: {len(lines)} task(s) sent")
    return ReminderResult(sent=sent, items=len(lines), errors=errors or None,
                          reason=None if sent else ("already sent today" if not errors else "delivery failed"))
