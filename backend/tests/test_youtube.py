import asyncio
import json

import httpx
import pytest

from app.enums import SourceStatus, SourceType
from app.llm.base import LLMProvider
from app.services import fetcher as fetcher_mod
from app.services.fetcher import FetchError, Fetcher
from app.services.pipeline import SourceInput, check_source
from app.services.youtube import Video, build_content, channel_id_from_html, parse_feed, parse_target, strip_boilerplate

run = asyncio.run
CID = "UC" + "a" * 22

FEED = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" xmlns:media="http://search.yahoo.com/mrss/"
      xmlns="http://www.w3.org/2005/Atom">
 <title>SSC Updates</title>
 <entry>
  <yt:videoId>abcdefghijk</yt:videoId><title>SSC CGL 2026 notification out</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=abcdefghijk"/>
  <published>2026-11-01T10:00:00+00:00</published>
  <media:group><media:description>Apply here: https://ssc.gov.in/apply. Last date 2026-12-01.</media:description></media:group>
 </entry>
 <entry>
  <yt:videoId>zyxwvutsrqp</yt:videoId><title>Old video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=zyxwvutsrqp"/>
  <published>2026-10-01T10:00:00+00:00</published>
  <media:group><media:description></media:description></media:group>
 </entry>
</feed>"""


@pytest.fixture(autouse=True)
def fast_backoff(monkeypatch):
    monkeypatch.setattr(fetcher_mod, "backoff", lambda attempt: 0)


@pytest.mark.parametrize("url,kind,value", [
    (f"https://www.youtube.com/channel/{CID}", "channel", CID),
    ("https://www.youtube.com/@SSCOfficial", "handle", "@SSCOfficial"),
    ("https://www.youtube.com/c/Some", "legacy", "c/Some"),
    ("https://www.youtube.com/user/Some/videos", "legacy", "user/Some"),
    ("https://www.youtube.com/playlist?list=PL123", "playlist", "PL123"),
    ("https://www.youtube.com/watch?v=abcdefghijk&t=3", "video", "abcdefghijk"),
    ("https://youtu.be/abcdefghijk", "video", "abcdefghijk"),
    ("https://www.youtube.com/shorts/abcdefghijk", "video", "abcdefghijk"),
])
def test_parse_target(url, kind, value):
    t = parse_target(url)
    assert (t.kind, t.value) == (kind, value)


def test_parse_target_rejects_search():
    with pytest.raises(FetchError):
        parse_target("https://www.youtube.com/results?search_query=x")


def test_channel_id_from_html():
    assert channel_id_from_html(f'..."externalId":"{CID}",...') == CID
    assert channel_id_from_html("nothing") is None
    other = "UC" + "b" * 22   # a recommended channel's id must never win over the page's own id
    page = f'"channelId":"{other}" ... <link rel="canonical" href="https://www.youtube.com/channel/{CID}">'
    assert channel_id_from_html(page) == CID
    assert channel_id_from_html(f'"channelId":"{other}"') is None


def test_feed_to_content():
    title, videos = parse_feed(FEED)
    assert title == "SSC Updates" and len(videos) == 2
    c = build_content("https://www.youtube.com/@x", "feed", title, videos)
    assert "SSC CGL 2026 notification out" in c.text and "Published: 2026-11-01" in c.text
    hrefs = [h for _, h in c.links]
    assert "https://ssc.gov.in/apply" in hrefs and "https://www.youtube.com/watch?v=abcdefghijk" in hrefs


def test_empty_feed_fails():
    with pytest.raises(FetchError):
        build_content("u", "u", "t", [])


class EchoLLM(LLMProvider):
    def __init__(self):
        self.prompts = []

    async def complete_json(self, system, user):
        self.prompts.append(user)
        return json.dumps({"notices": [{
            "notice_type": "recruitment", "organization": "Staff Selection Commission", "designation": "CGL 2026",
            "application_link": "https://ssc.gov.in/apply", "last_date": "2026-12-01"}]})


def test_handle_end_to_end():
    seen = []

    def handler(req: httpx.Request):
        seen.append(str(req.url))
        if req.url.path == "/@SSCOfficial":
            return httpx.Response(200, html=f'<html><link rel="canonical" href="https://www.youtube.com/channel/{CID}"></html>')
        if req.url.path == "/feeds/videos.xml":
            assert req.url.params["channel_id"] == CID
            return httpx.Response(200, text=FEED)
        return httpx.Response(404)

    llm = EchoLLM()

    async def go():
        async with Fetcher(transport=httpx.MockTransport(handler), per_domain_delay=0, playwright_enabled=False) as f:
            return await check_source(SourceInput(id=1, url="https://www.youtube.com/@SSCOfficial",
                                                  type=SourceType.youtube), f, llm)
    r = run(go())
    assert r.status == SourceStatus.ok, r.error
    assert r.notices[0].application_link == "https://ssc.gov.in/apply"   # grounded via description link
    assert "VIDEO: SSC CGL 2026" in llm.prompts[0]


def test_single_video_page():
    player = {"videoDetails": {"title": "RRB NTPC result", "shortDescription": "Result link https://rrb.gov.in/r"}}
    page = f"<script>var ytInitialPlayerResponse = {json.dumps(player)};</script>"

    async def go():
        async with Fetcher(transport=httpx.MockTransport(lambda r: httpx.Response(200, html=page)),
                           per_domain_delay=0, playwright_enabled=False) as f:
            return await f.fetch_youtube("https://youtu.be/abcdefghijk")
    c = run(go())
    assert c.title == "RRB NTPC result" and ("link in video: RRB NTPC result", "https://rrb.gov.in/r") in c.links


def test_channel_page_without_id_fails_cleanly():
    async def go():
        async with Fetcher(transport=httpx.MockTransport(lambda r: httpx.Response(200, html="<html>consent</html>")),
                           per_domain_delay=0, playwright_enabled=False) as f:
            return await check_source(SourceInput(url="https://www.youtube.com/@x", type=SourceType.youtube), f, EchoLLM())
    r = run(go())
    assert r.status == SourceStatus.failed and "channel id" in r.error


def test_strip_boilerplate_keeps_unique_lines_and_links():
    footer = "Join Telegram: https://t.me/x\nFollow us on Instagram\n#jobs #sarkari"
    vids = [Video(str(i) * 11, f"Job {i}", f"https://www.youtube.com/watch?v={str(i) * 11}", None,
                  f"Post {i}: apply at https://site{i}.in/apply\n{footer}") for i in range(4)]
    cleaned = strip_boilerplate([v.description for v in vids])
    assert cleaned[0] == "Post 0: apply at https://site0.in/apply"
    c = build_content("u", "u", "t", vids)
    assert "Follow us on Instagram" not in c.text and "Post 3: apply" in c.text
    hrefs = [h for _, h in c.links]
    assert "https://t.me/x" in hrefs and "https://site2.in/apply" in hrefs   # links still collected
    assert strip_boilerplate(["a\nb", "a\nc"]) == ["a\nb", "a\nc"]       # too few videos: untouched
