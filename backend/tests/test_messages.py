from datetime import date

from app.services.messages import NOT_MENTIONED, DigestMeta, NoticeView, build_email, format_html, format_text

LABELS = ["Organization", "Region", "Post", "Vacancies", "Opens", "Last date", "Apply link", "Source link"]


def view(**kw):
    base = dict(organization="Org", region="UP", designation="Clerk", vacancies=10, opens=date(2026, 3, 1),
                last_date=date(2026, 3, 15), apply_link="https://x.gov.in/apply", source_link="https://x.gov.in/n")
    base.update(kw)
    return NoticeView(**base)


def test_fields_in_order_and_not_mentioned_for_nulls():
    v = NoticeView(None, None, None, None, None, None, None, None)
    lines = format_text([v]).splitlines()[2:]
    assert [ln.split(":")[0] for ln in lines] == LABELS
    assert all(ln.endswith(NOT_MENTIONED) for ln in lines)


def test_dates_and_vacancies_render():
    t = format_text([view()])
    assert "Vacancies: 10" in t and "Opens: 01 Mar 2026" in t and "Last date: 15 Mar 2026" in t


def test_single_subject_and_digest_subject():
    assert build_email([view()])[0] == "New job: Clerk - Org"
    assert build_email([view(), view()])[0] == "GovJob Alert: 2 new openings"
    assert build_email([view(designation=None, organization=None)])[0] == "New government job notice"


def test_baseline_digest_has_more_line_with_dashboard_link():
    meta = DigestMeta("baseline", "SSC", more=5, more_url="https://dash.example.com/notices?source_id=1")
    subject, text, html = build_email([view(organization=f"Org {i}") for i in range(3)], meta)
    assert subject == "GovJob Alert: 3 current openings from SSC"
    assert text.endswith("+5 more - view all: https://dash.example.com/notices?source_id=1")
    assert "1.\nOrganization: Org 0" in text and 'href="https://dash.example.com/notices?source_id=1"' in html


def test_more_line_without_dashboard_url():
    assert format_text([view()], meta=DigestMeta("baseline", "SSC", more=2)).endswith(
        "+2 more - open the dashboard to see all")


def test_other_digest_shows_type_row_but_recruitment_does_not():
    other = view(notice_type="admit_card")
    assert "Type: Admit card" in format_text([other], meta=DigestMeta("other"))
    assert "Type:" not in format_text([view()])
    assert build_email([other], DigestMeta("other"))[0] == "GovJob Alert: 1 other update"


def test_html_is_escaped():
    h = format_html([view(organization="<script>alert(1)</script>", apply_link='https://x.gov.in/a?b="c"')])
    assert "<script>" not in h and "&lt;script&gt;" in h and '&quot;' in h


def test_dashboard_footer_on_new_alerts_but_not_next_to_more_line():
    from app.services.messages import format_telegram_messages
    url = "https://govjob-alert.vercel.app"
    meta = DigestMeta("new", dashboard_url=url)
    assert format_text([view()], meta=meta).endswith(f"Dashboard: {url}")
    assert f'<a href="{url}">Open dashboard</a>' in format_html([view()], meta)
    assert format_telegram_messages([view()], meta)[-1].endswith(f"Dashboard: {url}")
    both = DigestMeta("baseline", "X", more=2, more_url=url + "/notices", dashboard_url=url)
    assert "Dashboard:" not in format_text([view()], meta=both) and "Open dashboard" not in format_html([view()], both)
    assert "Dashboard:" not in format_text([view()])      # no URL configured -> no footer
