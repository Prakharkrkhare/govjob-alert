"""Which saved notices count as 'currently open' for a source's first digest (and 'Re-send current openings')."""
from datetime import date, timedelta

from app.enums import NoticeType

BASELINE_CAP = 20
RECENT_DAYS = 30


def is_available(n, today: date) -> bool:
    """recruitment AND (last_date >= today  OR  (no last_date AND opened within the last 30 days)).

    The schema has no 'published' date, so application_open_date is the recency signal. A notice with
    neither date cannot be shown to be current, so it is not 'available'. `today` is the IST date."""
    if n.notice_type != NoticeType.recruitment:
        return False
    if n.last_date is not None:
        return n.last_date >= today
    return n.application_open_date is not None and n.application_open_date >= today - timedelta(days=RECENT_DAYS)


def recency_key(n) -> tuple:
    return (n.application_open_date or date.min, n.last_date or date.min, n.id or 0)


def select_digest(notices, today: date, cap: int = BASELINE_CAP) -> tuple[list, int]:
    """(notices to show, how many more were left out), most recent first."""
    avail = sorted((n for n in notices if is_available(n, today)), key=recency_key, reverse=True)
    return avail[:cap], max(0, len(avail) - cap)


def dashboard_link(dashboard_url: str | None, source_id: int) -> str | None:
    return f"{dashboard_url.rstrip('/')}/notices?source_id={source_id}" if dashboard_url else None
