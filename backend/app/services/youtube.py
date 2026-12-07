"""Stage 6: YouTube sources without an API key.

Channels and playlists are read through YouTube's public Atom feeds (latest ~15 uploads, with titles and
full descriptions). A single video is read from its watch page. Either way the result is a normal
FetchedContent — one text block listing the videos (title, date, link, description) plus every link found in
the descriptions — so the existing LLM extraction, grounding, dedup and alerting work unchanged.

Supported URL shapes:
  youtube.com/channel/UC...        youtube.com/@handle        youtube.com/c/name    youtube.com/user/name
  youtube.com/playlist?list=...    youtube.com/watch?v=...    youtu.be/ID           youtube.com/shorts/ID
"""
import html as html_mod
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from app.services.fetcher import HARD_TEXT_CAP, FetchedContent, FetchError, hash_text

FEED = "https://www.youtube.com/feeds/videos.xml"
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}
MAX_VIDEOS = 15
DESC_CHARS = 2500   # per video; descriptions of recruitment videos are mostly link lists

_CHANNEL_ID = re.compile(r"^UC[\w-]{22}$")
_VIDEO_ID = re.compile(r"^[\w-]{11}$")
_URL_IN_TEXT = re.compile(r"https?://[^\s<>\"')\]]+")
# Most specific first. A bare "channelId" is NOT used: channel pages also embed other channels' ids
# (recommendations, featured channels), so it could resolve a handle to the wrong channel.
_PAGE_CHANNEL_PATTERNS = (
    re.compile(r'<link rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"'),
    re.compile(r'<meta property="og:url" content="https://www\.youtube\.com/channel/(UC[\w-]{22})"'),
    re.compile(r'<meta itemprop="(?:channelId|identifier)" content="(UC[\w-]{22})"'),
    re.compile(r'"externalId":"(UC[\w-]{22})"'),
    re.compile(r'"browseId":"(UC[\w-]{22})","canonicalBaseUrl"'),
)


@dataclass
class YTTarget:
    kind: str            # "channel" | "handle" | "legacy" | "playlist" | "video"
    value: str


@dataclass
class Video:
    video_id: str
    title: str
    url: str
    published: str | None
    description: str


def parse_target(url: str) -> YTTarget:
    """Classify a YouTube URL. Raises FetchError for shapes we cannot read."""
    p = urlsplit(url)
    host = (p.hostname or "").lower()
    path = [x for x in p.path.split("/") if x]
    qs = parse_qs(p.query)
    if host == "youtu.be":
        if path and _VIDEO_ID.match(path[0]):
            return YTTarget("video", path[0])
        raise FetchError("unrecognised youtu.be link")
    if path[:1] == ["watch"] and qs.get("v") and _VIDEO_ID.match(qs["v"][0]):
        return YTTarget("video", qs["v"][0])
    if path[:1] in (["shorts"], ["live"], ["embed"]) and len(path) > 1 and _VIDEO_ID.match(path[1]):
        return YTTarget("video", path[1])
    if qs.get("list"):
        return YTTarget("playlist", qs["list"][0])
    if path[:1] == ["channel"] and len(path) > 1 and _CHANNEL_ID.match(path[1]):
        return YTTarget("channel", path[1])
    if path and path[0].startswith("@"):
        return YTTarget("handle", path[0])
    if path[:1] in (["c"], ["user"]) and len(path) > 1:
        return YTTarget("legacy", "/".join(path[:2]))
    if len(path) == 1 and path[0] not in ("feed", "results", "playlist", "watch"):
        return YTTarget("legacy", path[0])           # youtube.com/SomeName (old vanity URL)
    raise FetchError("unsupported YouTube URL: use a channel, @handle, playlist or video link")


def channel_id_from_html(page: str) -> str | None:
    for rx in _PAGE_CHANNEL_PATTERNS:
        m = rx.search(page)
        if m:
            return m.group(1)
    return None


def parse_feed(xml_text: str) -> tuple[str | None, list[Video]]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as e:
        raise FetchError(f"YouTube feed was not valid XML: {e}")
    title = root.findtext("a:title", default=None, namespaces=NS)
    videos: list[Video] = []
    for e in root.findall("a:entry", NS)[:MAX_VIDEOS]:
        vid = e.findtext("yt:videoId", default="", namespaces=NS)
        link = e.find("a:link", NS)
        url = (link.get("href") if link is not None else None) or f"https://www.youtube.com/watch?v={vid}"
        desc = e.findtext("media:group/media:description", default="", namespaces=NS) or ""
        videos.append(Video(vid, (e.findtext("a:title", default="", namespaces=NS) or "").strip(), url,
                            e.findtext("a:published", default=None, namespaces=NS), desc.strip()))
    return title, videos


def video_from_watch_html(video_id: str, page: str) -> Video:
    title = desc = None
    published = None
    m = re.search(r"var ytInitialPlayerResponse\s*=\s*(\{.+?\});\s*(?:var |</script>)", page, re.S)
    if m:
        try:
            details = json.loads(m.group(1)).get("videoDetails") or {}
            title, desc = details.get("title"), details.get("shortDescription")
        except ValueError:
            pass
    if title is None:
        t = re.search(r'<meta (?:property|name)="og:title" content="([^"]*)"', page)
        title = html_mod.unescape(t.group(1)) if t else None
    if desc is None:
        d = re.search(r'<meta (?:property|name)="og:description" content="([^"]*)"', page)
        desc = html_mod.unescape(d.group(1)) if d else ""
    pd = re.search(r'<meta itemprop="(?:datePublished|uploadDate)" content="([^"]+)"', page)
    if pd:
        published = pd.group(1)
    if not title:
        raise FetchError("could not read the video page (removed, private or consent wall?)")
    return Video(video_id, title.strip(), f"https://www.youtube.com/watch?v={video_id}", published, (desc or "").strip())


def strip_boilerplate(descriptions: list[str], share: float = 0.6) -> list[str]:
    """Drop lines that most videos repeat (channel footer: social links, disclaimers, hashtags).
    Links in those lines are still collected separately by build_content."""
    if len(descriptions) < 3:
        return descriptions
    counts: dict[str, int] = {}
    for d in descriptions:
        for line in {ln.strip() for ln in d.splitlines() if ln.strip()}:
            counts[line] = counts.get(line, 0) + 1
    common = {ln for ln, c in counts.items() if c >= max(3, share * len(descriptions))}
    out = []
    for d in descriptions:
        kept = [ln for ln in d.splitlines() if ln.strip() not in common]
        out.append(re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip())
    return out


def build_content(url: str, final_url: str, heading: str | None, videos: list[Video]) -> FetchedContent:
    """One readable text block. The hash ignores nothing volatile: feeds only change when videos do."""
    if not videos:
        raise FetchError("no videos found for this YouTube source")
    blocks: list[str] = []
    links: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(label: str, href: str) -> None:
        href = href.rstrip(".,;")
        if href not in seen:
            seen.add(href)
            links.append((label[:150], href))

    cleaned = strip_boilerplate([v.description for v in videos])
    for v, clean in zip(videos, cleaned):
        desc = clean[:DESC_CHARS]
        date = (v.published or "")[:10]
        blocks.append(f"VIDEO: {v.title}\nPublished: {date or 'unknown'}\nVideo link: {v.url}\n{desc}".strip())
        add(v.title, v.url)
        for u in _URL_IN_TEXT.findall(v.description):
            add(f"link in video: {v.title}", u)
    text = (f"YouTube: {heading}\n\n" if heading else "") + "\n\n---\n\n".join(blocks)
    text = text[:HARD_TEXT_CAP]
    return FetchedContent(url, final_url, "html", text, links, hash_text(text), "httpx", heading)


async def fetch_youtube(fetcher, url: str) -> FetchedContent:
    """`fetcher` is a live app.services.fetcher.Fetcher (we reuse its client, retries and rate limiting)."""
    t = parse_target(url)
    if t.kind == "video":
        resp = await fetcher._http_get(f"https://www.youtube.com/watch?v={t.value}&hl=en")
        v = video_from_watch_html(t.value, resp.text)
        return build_content(url, str(resp.url), v.title, [v])

    if t.kind == "playlist":
        feed_url = f"{FEED}?playlist_id={t.value}"
    else:
        cid = t.value if t.kind == "channel" else None
        if cid is None:
            page_url = f"https://www.youtube.com/{t.value}"
            resp = await fetcher._http_get(page_url)
            cid = channel_id_from_html(resp.text)
            if not cid:
                raise FetchError("could not find the channel id on the YouTube page (consent wall or bad link)")
        feed_url = f"{FEED}?channel_id={cid}"
    resp = await fetcher._http_get(feed_url)
    heading, videos = parse_feed(resp.text)
    return build_content(url, feed_url, heading, videos)
