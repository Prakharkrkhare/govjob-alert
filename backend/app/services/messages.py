"""Alert text shared by email (plain + HTML) and Telegram."""
from dataclasses import dataclass
from datetime import date
from html import escape
from typing import Literal

NOT_MENTIONED = "Not mentioned"
_TYPE_LABELS = {"result": "Result", "admit_card": "Admit card", "exam_date_change": "Exam date change",
                "other": "Other"}


@dataclass(frozen=True)
class NoticeView:
    organization: str | None
    region: str | None
    designation: str | None
    vacancies: int | None
    opens: date | None
    last_date: date | None
    apply_link: str | None
    source_link: str | None
    notice_type: str = "recruitment"

    @classmethod
    def from_notice(cls, n, source_url: str | None) -> "NoticeView":
        # "Source link" = the notice itself when we have it, otherwise the monitored page.
        nt = n.notice_type.value if n.notice_type is not None else "recruitment"
        return cls(n.organization, n.region, n.designation, n.vacancies, n.application_open_date,
                   n.last_date, n.application_link, n.notice_link or source_url, nt)


@dataclass(frozen=True)
class DigestMeta:
    kind: Literal["new", "baseline", "other"] = "new"
    source_label: str | None = None   # baseline digests
    more: int = 0                     # openings not shown (cap)
    more_url: str | None = None       # dashboard link for the "+N more" line
    dashboard_url: str | None = None  # footer link when there is no "+N more" line


def _s(x: str | None) -> str:
    return x if x else NOT_MENTIONED


def _d(d: date | None) -> str:
    return d.strftime("%d %b %Y") if d else NOT_MENTIONED


def _rows(v: NoticeView) -> list[tuple[str, str, bool]]:
    """(label, value, is_link). The 8 standard fields, in order; 'Type' is added only for non-recruitment."""
    rows = [
        ("Organization", _s(v.organization), False),
        ("Region", _s(v.region), False),
        ("Post", _s(v.designation), False),
        ("Vacancies", str(v.vacancies) if v.vacancies is not None else NOT_MENTIONED, False),
        ("Opens", _d(v.opens), False),
        ("Last date", _d(v.last_date), False),
        ("Apply link", _s(v.apply_link), True),
        ("Source link", _s(v.source_link), True),
    ]
    if v.notice_type != "recruitment":
        rows.insert(0, ("Type", _TYPE_LABELS.get(v.notice_type, v.notice_type), False))
    return rows


def _heading(views: list[NoticeView], meta: DigestMeta) -> str:
    n = len(views)
    plural = "" if n == 1 else "s"
    if meta.kind == "baseline":
        return f"GovJob Alert: {n} current opening{plural} from {meta.source_label or 'a monitored source'}"
    if meta.kind == "other":
        return f"GovJob Alert: {n} other update{plural}"
    return "GovJob Alert: new opening" if n == 1 else f"GovJob Alert: {n} new openings"


def more_line(meta: DigestMeta) -> str | None:
    if meta.more <= 0:
        return None
    if meta.more_url:
        return f"+{meta.more} more - view all: {meta.more_url}"
    return f"+{meta.more} more - open the dashboard to see all"


def dashboard_line(meta: DigestMeta) -> str | None:
    """Footer link to the dashboard for messages that have no "+N more" line."""
    return f"Dashboard: {meta.dashboard_url}" if meta.dashboard_url and not more_line(meta) else None


def notice_text(v: NoticeView) -> str:
    return "\n".join(f"{k}: {val}" for k, val, _ in _rows(v))


def format_text(views: list[NoticeView], *, meta: DigestMeta = DigestMeta()) -> str:
    head = _heading(views, meta)
    if len(views) == 1 and meta.kind == "new":
        body = notice_text(views[0])
    else:
        body = "\n\n".join(f"{i}.\n{notice_text(v)}" for i, v in enumerate(views, 1))
    out = f"{head}\n\n{body}"
    extra = more_line(meta) or dashboard_line(meta)
    return f"{out}\n\n{extra}" if extra else out


def _html_notice(v: NoticeView) -> str:
    cells = []
    for k, val, is_link in _rows(v):
        if is_link and val != NOT_MENTIONED:
            u = escape(val, quote=True)
            shown = f'<a href="{u}">{escape(val)}</a>'
        else:
            shown = escape(val)
        cells.append(
            f'<tr><td style="padding:2px 12px 2px 0;color:#555;vertical-align:top"><b>{escape(k)}</b></td>'
            f'<td style="padding:2px 0">{shown}</td></tr>'
        )
    return ('<table style="border-collapse:collapse;font:14px/1.5 -apple-system,Segoe UI,Arial,sans-serif">'
            + "".join(cells) + "</table>")


def format_html(views: list[NoticeView], meta: DigestMeta = DigestMeta()) -> str:
    numbered = not (len(views) == 1 and meta.kind == "new")
    body = "".join(
        '<div style="margin:0 0 18px;padding:0 0 14px;border-bottom:1px solid #e5e5e5">'
        + (f"<div style='font-weight:600;margin-bottom:4px'>{i}.</div>" if numbered else "")
        + _html_notice(v) + "</div>"
        for i, v in enumerate(views, 1)
    )
    extra = more_line(meta)
    if extra:
        if meta.more_url:
            u = escape(meta.more_url, quote=True)
            extra_html = f'+{meta.more} more - <a href="{u}">view all</a>'
        else:
            extra_html = escape(extra)
        body += f'<p style="margin:0;font-weight:600">{extra_html}</p>'
    elif meta.dashboard_url:
        u = escape(meta.dashboard_url, quote=True)
        body += f'<p style="margin:0"><a href="{u}">Open dashboard</a></p>'
    return ('<div style="font:14px/1.5 -apple-system,Segoe UI,Arial,sans-serif;max-width:640px">'
            f'<h3 style="margin:0 0 14px">{escape(_heading(views, meta))}</h3>{body}</div>')


def email_subject(views: list[NoticeView], meta: DigestMeta = DigestMeta()) -> str:
    if len(views) == 1 and meta.kind == "new":
        v = views[0]
        parts = [p for p in (v.designation, v.organization) if p]
        return "New job: " + " - ".join(parts) if parts else "New government job notice"
    return _heading(views, meta)


def build_email(views: list[NoticeView], meta: DigestMeta = DigestMeta()) -> tuple[str, str, str]:
    return email_subject(views, meta), format_text(views, meta=meta), format_html(views, meta)


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def notice_telegram(v: NoticeView) -> str:
    """One notice as Telegram HTML. Values are clipped so a message can never blow the size limit, and
    escaped so a stray < or & in a notice can never break the markup."""
    return "\n".join(
        f"<b>{escape(k)}:</b> {escape(_clip(val, 600 if is_link else 300))}" for k, val, is_link in _rows(v))


def format_telegram_messages(views: list[NoticeView], meta: DigestMeta = DigestMeta(), limit: int = 3500) -> list[str]:
    """The digest as one or more Telegram messages (HTML) of at most `limit` characters. Notices are never
    split; the "+N more" line goes on the last message."""
    heading = escape(_heading(views, meta))
    head, cont = f"<b>{heading}</b>", f"<b>{heading} (cont.)</b>"
    numbered = not (len(views) == 1 and meta.kind == "new")
    blocks = [(f"{i}.\n" if numbered else "") + notice_telegram(v) for i, v in enumerate(views, 1)]

    messages: list[str] = []
    cur = head
    for b in blocks:
        if len(cur) + 2 + len(b) > limit:
            messages.append(cur)
            cur = cont
        cur += "\n\n" + b
    extra = more_line(meta) or dashboard_line(meta)
    if extra:
        extra = escape(extra)
        if len(cur) + 2 + len(extra) > limit:
            messages.append(cur)
            cur = extra
        else:
            cur += "\n\n" + extra
    messages.append(cur)
    return messages
