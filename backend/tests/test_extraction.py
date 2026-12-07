import asyncio
import json
from datetime import date

import pytest

from app.llm.base import LLMProvider
from app.services.extraction import ExtractionError, extract_notices
from app.services.fetcher import FetchedContent, hash_text

run = asyncio.run

TEXT = ("State Bank Recruitment 2026. Junior Associate posts in Uttar Pradesh. "
        "Total vacancies 1,200. Last date to apply 2026-03-15. Clerk posts also available.")
LINKS = [("Apply online", "https://sbi.example.gov.in/apply"),
         ("Notification", "https://sbi.example.gov.in/notif.pdf")]


class FakeLLM(LLMProvider):
    name = "fake"

    def __init__(self, *outputs):
        self.outputs = list(outputs)
        self.calls = 0
        self.prompts: list[str] = []

    async def complete_json(self, system, user):
        self.calls += 1
        self.prompts.append(user)
        return self.outputs.pop(0)


def content(text=TEXT, links=LINKS):
    return FetchedContent("https://sbi.example.gov.in/jobs", "https://sbi.example.gov.in/jobs", "html",
                          text, links, hash_text(text), "httpx", "Jobs")


GOOD = {"notices": [{
    "organization": "State Bank", "region": "Uttar Pradesh", "designation": "Junior Associate",
    "vacancies": "1,200", "application_open_date": "Not mentioned", "last_date": "2026-03-15",
    "exam_date": "15/04/2026", "application_link": "https://sbi.example.gov.in/apply",
    "notice_link": "https://made-up.example.com/x",
    "notification_pdf_url": "https://sbi.example.gov.in/notif.pdf/",
    "raw_excerpt": "Junior Associate posts in Uttar Pradesh",
}]}


def test_validation_coercion_and_grounding():
    out = run(extract_notices(FakeLLM(json.dumps(GOOD)), content()))
    (n,) = out.notices
    assert n.vacancies == 1200
    assert n.application_open_date is None            # "Not mentioned" -> null
    assert n.last_date == date(2026, 3, 15)
    assert n.exam_date is None                        # non-ISO date -> null
    assert n.application_link == "https://sbi.example.gov.in/apply"
    assert n.notification_pdf_url == "https://sbi.example.gov.in/notif.pdf/"   # trailing slash tolerated
    assert n.notice_link is None                      # not on the page -> never kept
    assert any("notice_link" in w for w in out.warnings)
    assert n.raw_excerpt == "Junior Associate posts in Uttar Pradesh"


def test_non_verbatim_excerpt_is_dropped():
    bad = {"notices": [{**GOOD["notices"][0], "raw_excerpt": "something the page never said"}]}
    (n,) = run(extract_notices(FakeLLM(json.dumps(bad)), content())).notices
    assert n.raw_excerpt is None


def test_vacancies_junk_becomes_null():
    d = {"notices": [{"designation": "X", "vacancies": "Various"}, {"designation": "Y", "vacancies": 0}]}
    out = run(extract_notices(FakeLLM(json.dumps(d)), content()))
    assert [n.vacancies for n in out.notices] == [None, None]


def test_fenced_json_and_bare_list_are_accepted():
    fenced = "```json\n" + json.dumps(GOOD) + "\n```"
    assert len(run(extract_notices(FakeLLM(fenced), content())).notices) == 1
    bare = json.dumps(GOOD["notices"])
    assert len(run(extract_notices(FakeLLM(bare), content())).notices) == 1


def test_retries_once_then_succeeds():
    llm = FakeLLM("this is not json", json.dumps(GOOD))
    out = run(extract_notices(llm, content()))
    assert llm.calls == 2 and len(out.notices) == 1
    assert "rejected" in llm.prompts[1]


def test_fails_after_second_invalid_reply():
    llm = FakeLLM("nope", '{"wrong": true}')
    with pytest.raises(ExtractionError):
        run(extract_notices(llm, content()))
    assert llm.calls == 2


def test_keyword_filter():
    d = {"notices": [{"designation": "Junior Clerk"}, {"designation": "Civil Engineer"}]}
    out = run(extract_notices(FakeLLM(json.dumps(d)), content(), ["clerk"]))
    assert [n.designation for n in out.notices] == ["Junior Clerk"]
    assert out.filtered_out == 1
