import asyncio
import json

import httpx
import pytest

from app.enums import SourceStatus, SourceType
from app.llm.base import LLMProvider
from app.services import fetcher as fetcher_mod
from app.services.fetcher import FetchError, Fetcher
from app.services.pipeline import SourceInput, check_many, check_source

run = asyncio.run

HTML = ("<html><head><title>Recruitment</title></head><body><nav><a href='/home'>Home</a></nav><main>"
        "<h1>Latest Notifications</h1>" + "<p>Junior Clerk recruitment notice 2026 details and eligibility.</p>" * 20 +
        "<a href='/apply/1?utm_source=x#top'>Apply Online</a><a href='files/notice.pdf'>Notification PDF</a>"
        "<a href='javascript:void(0)'>x</a></main></body></html>")


def make_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for o in offs:
        out += b"%010d 00000 n \n" % o
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objs) + 1, xref)
    return out


def mk(handler, **kw):
    return Fetcher(transport=httpx.MockTransport(handler), per_domain_delay=0, playwright_enabled=False, **kw)


@pytest.fixture(autouse=True)
def fast_backoff(monkeypatch):
    monkeypatch.setattr(fetcher_mod, "backoff", lambda attempt: 0)


class CountingLLM(LLMProvider):
    name = "fake"

    def __init__(self):
        self.calls = 0

    async def complete_json(self, system, user):
        self.calls += 1
        return json.dumps({"notices": []})


def test_html_text_and_links():
    async def go():
        async with mk(lambda r: httpx.Response(200, html=HTML)) as f:
            return await f.fetch("https://x.gov.in/jobs")
    c = run(go())
    assert c.kind == "html" and c.method == "httpx" and "Junior Clerk" in c.text
    hrefs = {h for _, h in c.links}
    assert "https://x.gov.in/apply/1?utm_source=x" in hrefs        # fragment stripped
    assert "https://x.gov.in/files/notice.pdf" in hrefs            # relative resolved
    assert not any(h.startswith("javascript") for h in hrefs)


def test_json_feed_text_and_links():
    """AJAX listing endpoints (e.g. upessc.up.gov.in/Home/Get_Advertisments) return double-encoded JSON whose
    strings hold HTML; the text and the relative PDF links inside must come through."""
    import json
    items = [{"title": '<a href="/Advertisment/abc.pdf"><b>10/2026 UP-TET online application form</b></a>',
              "url": '<a href="https://apply.example.org/">Apply</a>', "date": "24-11-2026"}]
    body = json.dumps(json.dumps(items))
    async def go():
        async with mk(lambda r: httpx.Response(200, content=body.encode(),
                                               headers={"content-type": "application/json; charset=utf-8"})) as f:
            return await f.fetch("https://x.gov.in/Home/Get_Advertisments")
    c = run(go())
    assert "UP-TET online application form" in c.text and "24-11-2026" in c.text
    hrefs = {h for _, h in c.links}
    assert "https://x.gov.in/Advertisment/abc.pdf" in hrefs and "https://apply.example.org/" in hrefs


def test_json_to_html_ignores_non_json():
    from app.services.fetcher import json_to_html
    assert json_to_html("<html>not json</html>") is None
    assert "<div>x: a | n: 1</div>" in json_to_html('[{"x": "a", "n": 1, "b": true, "z": null}]')


def test_pdf_is_parsed_by_content_sniffing():
    pdf = make_pdf("Junior Clerk vacancies 120")
    async def go():
        async with mk(lambda r: httpx.Response(200, content=pdf, headers={"content-type": "application/pdf"})) as f:
            return await f.fetch("https://x.gov.in/n.pdf")
    c = run(go())
    assert c.kind == "pdf" and "Junior Clerk" in c.text


def test_retries_on_503_then_succeeds():
    calls = {"n": 0}
    def handler(req):
        calls["n"] += 1
        return httpx.Response(503) if calls["n"] == 1 else httpx.Response(200, html=HTML)
    async def go():
        async with mk(handler, retries=2) as f:
            return await f.fetch("https://x.gov.in/jobs")
    assert "Junior Clerk" in run(go()).text and calls["n"] == 2


def test_404_is_not_retried():
    calls = {"n": 0}
    def handler(req):
        calls["n"] += 1
        return httpx.Response(404)
    async def go():
        async with mk(handler, retries=2) as f:
            await f.fetch("https://x.gov.in/missing")
    with pytest.raises(FetchError, match="404"):
        run(go())
    assert calls["n"] == 1


def test_unchanged_hash_skips_llm():
    llm = CountingLLM()
    async def go():
        async with mk(lambda r: httpx.Response(200, html=HTML)) as f:
            first = await check_source(SourceInput(url="https://x.gov.in/jobs", type=SourceType.webpage), f, llm)
            second = await check_source(
                SourceInput(url="https://x.gov.in/jobs", type=SourceType.webpage,
                            last_content_hash=first.content_hash), f, llm)
            return first, second
    first, second = run(go())
    assert first.status == SourceStatus.ok and first.llm_called
    assert second.status == SourceStatus.unchanged and not second.llm_called
    assert llm.calls == 1


def test_one_failing_source_does_not_abort_the_run():
    def handler(req):
        return httpx.Response(404) if req.url.host == "bad.gov.in" else httpx.Response(200, html=HTML)
    srcs = [SourceInput(id=i, url=f"https://{h}/jobs", type=SourceType.webpage)
            for i, h in enumerate(["ok1.gov.in", "bad.gov.in", "ok2.gov.in"])]
    async def go():
        async with mk(handler) as f:
            return await check_many(srcs, f, CountingLLM(), concurrency=2)
    res = run(go())
    assert [r.status for r in res] == [SourceStatus.ok, SourceStatus.failed, SourceStatus.ok]
    assert "404" in res[1].error
