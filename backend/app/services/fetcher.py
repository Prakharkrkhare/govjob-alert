"""Async fetching: httpx first, Playwright fallback for bot-blocked / JS-rendered pages, pdfplumber for PDFs."""
import asyncio
import hashlib
import io
import json
import random
import re
import time
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
import trafilatura
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
RETRY_STATUS = {429, 500, 502, 503, 504}
BLOCK_STATUS = {401, 403, 406, 429, 503}   # worth trying a real browser
MIN_TEXT_CHARS = 300                        # less than this from httpx => probably JS-rendered
HARD_TEXT_CAP = 300_000
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024
MAX_PDF_PAGES = 40
BLOCK_MARKERS = ("just a moment", "attention required", "access denied", "enable javascript",
                 "captcha", "verify you are human", "checking your browser")

_WS = re.compile(r"\s+")
_SKIP_HREF = ("#", "javascript:", "mailto:", "tel:", "data:", "sms:")


class FetchError(Exception):
    def __init__(self, message: str, *, fallback_ok: bool = False):
        super().__init__(message)
        self.fallback_ok = fallback_ok


@dataclass
class FetchedContent:
    url: str
    final_url: str
    kind: Literal["html", "pdf"]
    text: str
    links: list[tuple[str, str]]          # (anchor text, absolute href)
    content_hash: str
    method: Literal["httpx", "playwright"]
    title: str | None = None


def collapse_ws(s: str) -> str:
    return _WS.sub(" ", s).strip()


def hash_text(text: str) -> str:
    return hashlib.sha256(collapse_ws(text).encode("utf-8")).hexdigest()


def backoff(attempt: int) -> float:
    return min(2 ** attempt, 10) + random.random()


def _retry_after(resp: httpx.Response) -> float | None:
    try:
        return min(float(resp.headers.get("retry-after", "")), 30.0)
    except ValueError:
        return None


# ---------- parsing (CPU-bound; run in threads) ----------

def extract_html(html: str, base_url: str) -> tuple[str, list[tuple[str, str]], str | None]:
    soup = BeautifulSoup(html, "lxml")
    title = collapse_ws(soup.title.get_text(" ")) if soup.title else None

    base_tag = soup.find("base", href=True)
    base = urljoin(base_url, base_tag["href"]) if base_tag else base_url

    links: list[tuple[str, str]] = []
    index: dict[str, int] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.lower().startswith(_SKIP_HREF):
            continue
        absu = urljoin(base, href).split("#")[0]
        if not absu.lower().startswith(("http://", "https://")):
            continue
        label = collapse_ws(a.get_text(" "))[:150] or collapse_ws(a.get("title", ""))[:150]
        if absu in index:
            i = index[absu]
            if not links[i][0] and label:
                links[i] = (label, absu)
        else:
            index[absu] = len(links)
            links.append((label, absu))

    # Fallback text: everything visible (keeps nav/footer noise but never loses listing tables).
    for t in soup(["script", "style", "noscript", "template"]):
        t.decompose()
    lines = (collapse_ws(line) for line in soup.get_text("\n").splitlines())
    fallback = "\n".join(line for line in lines if line)

    main = trafilatura.extract(
        html, url=base_url, include_tables=True, include_links=False,
        include_comments=False, favor_recall=True,
    )
    text = main if main and len(main) >= 0.5 * len(fallback) else fallback
    return text.strip(), links, title


def _json_leaves(v, key: str | None = None):
    """Scalar values as 'key: value' (the field name tells the LLM what a bare date or number means)."""
    if isinstance(v, dict):
        for k, x in v.items():
            yield from _json_leaves(x, str(k))
    elif isinstance(v, list):
        for x in v:
            yield from _json_leaves(x, key)
    elif isinstance(v, (str, int, float)) and not isinstance(v, bool) and str(v).strip():
        yield f"{key}: {v}" if key else str(v)


def json_to_html(raw: str) -> str | None:
    """A JSON listing feed (the AJAX endpoint behind a JavaScript-rendered page) -> simple HTML, one <div> per
    item, so its text and the <a href> links inside its strings are read like a normal page. Handles
    double-encoded JSON (a JSON string that holds JSON). None if it is not JSON."""
    try:
        data = json.loads(raw)
        for _ in range(3):
            if isinstance(data, str) and data.lstrip()[:1] in ("[", "{"):
                data = json.loads(data)
            else:
                break
    except ValueError:
        return None
    items = data if isinstance(data, list) else [data]
    rows = (" | ".join(_json_leaves(item)) for item in items)
    return "<html><body>\n" + "\n".join(f"<div>{r}</div>" for r in rows if r) + "\n</body></html>"


def extract_pdf(data: bytes) -> tuple[str, list[tuple[str, str]]]:
    import pdfplumber

    parts: list[str] = []
    links: dict[str, None] = {}
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for page in pdf.pages[:MAX_PDF_PAGES]:
            parts.append(page.extract_text() or "")
            for h in page.hyperlinks or []:
                uri = h.get("uri")
                if uri and uri.lower().startswith(("http://", "https://")):
                    links.setdefault(uri, None)
    return "\n".join(parts).strip(), [("", u) for u in links]


def _build_html(url: str, final_url: str, html: str, method: str) -> FetchedContent:
    text, links, title = extract_html(html, final_url)
    text = text[:HARD_TEXT_CAP]
    return FetchedContent(url, final_url, "html", text, links, hash_text(text), method, title)  # type: ignore[arg-type]


def _build_pdf(url: str, final_url: str, data: bytes) -> FetchedContent:
    text, links = extract_pdf(data)
    if not text:
        raise FetchError("PDF has no extractable text (scanned image?)")
    text = text[:HARD_TEXT_CAP]
    return FetchedContent(url, final_url, "pdf", text, links, hash_text(text), "httpx")


def looks_blocked(text: str) -> bool:
    low = text.lower()
    return len(text) < 2500 and any(m in low for m in BLOCK_MARKERS)


# ---------- rate limiting ----------

class DomainLimiter:
    """At most one request start per `delay` seconds per host."""

    def __init__(self, delay: float):
        self.delay = delay
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._last: dict[str, float] = {}

    async def wait(self, host: str) -> None:
        if self.delay <= 0:
            return
        async with self._locks[host]:
            last = self._last.get(host)
            if last is not None:
                gap = self.delay - (time.monotonic() - last)
                if gap > 0:
                    await asyncio.sleep(gap)
            self._last[host] = time.monotonic()


# ---------- fetcher ----------

class Fetcher:
    def __init__(
        self, *, timeout: float = 20.0, retries: int = 2, per_domain_delay: float = 1.0,
        playwright_enabled: bool = True, playwright_concurrency: int = 2,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.timeout = timeout
        self.retries = retries
        self.playwright_enabled = playwright_enabled
        self._transport = transport
        self._limiter = DomainLimiter(per_domain_delay)
        self._client: httpx.AsyncClient | None = None
        self._insecure: httpx.AsyncClient | None = None
        self._pw_sem = asyncio.Semaphore(playwright_concurrency)
        self._pw_lock = asyncio.Lock()
        self._pw = None
        self._browser = None

    @classmethod
    def from_config(cls, **overrides) -> "Fetcher":
        from app.config import get_config
        cfg = get_config()
        params = dict(
            timeout=cfg.fetch_timeout_seconds, retries=cfg.fetch_retries,
            per_domain_delay=cfg.per_domain_delay_seconds, playwright_enabled=cfg.playwright_enabled,
        )
        params.update(overrides)
        return cls(**params)

    async def __aenter__(self) -> "Fetcher":
        kw = dict(
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-IN,en;q=0.9",
            },
            timeout=httpx.Timeout(self.timeout),
            follow_redirects=True,
        )
        if self._transport is not None:
            self._client = self._insecure = httpx.AsyncClient(transport=self._transport, **kw)
        else:
            self._client = httpx.AsyncClient(**kw)
            # Many government sites ship broken certificate chains. Used ONLY after a verification
            # failure, for read-only GETs of public pages (no credentials are ever sent).
            self._insecure = httpx.AsyncClient(verify=False, **kw)
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        for c in {id(self._client): self._client, id(self._insecure): self._insecure}.values():
            if c is not None:
                await c.aclose()
        if self._browser is not None:
            await self._browser.close()
        if self._pw is not None:
            await self._pw.stop()
        self._browser = self._pw = None

    # ----- public -----

    async def fetch(self, url: str) -> FetchedContent:
        weak: FetchedContent | None = None
        try:
            resp = await self._http_get(url)
            data = resp.content
            final_url = str(resp.url)
            ctype = resp.headers.get("content-type", "").lower()
            if "application/pdf" in ctype or data[:5] == b"%PDF-":
                return await asyncio.to_thread(_build_pdf, url, final_url, data)
            body = resp.text
            if "json" in ctype:
                body = json_to_html(body) or body
            content = await asyncio.to_thread(_build_html, url, final_url, body, "httpx")
            if len(content.text) >= MIN_TEXT_CHARS and not looks_blocked(content.text):
                return content
            weak = content
            primary = FetchError("page returned little or no text (JS-rendered or bot challenge)", fallback_ok=True)
        except FetchError as e:
            if not e.fallback_ok:
                raise
            primary = e

        if not self.playwright_enabled:
            if weak and weak.text:
                return weak
            raise primary
        try:
            html, final_url = await self._playwright_html(url)
        except Exception as e:  # playwright missing, browser crash, navigation timeout...
            if weak and weak.text:
                return weak
            raise FetchError(f"{primary}; browser fallback failed: {type(e).__name__}: {e}"[:400])
        content = await asyncio.to_thread(_build_html, url, final_url, html, "playwright")
        if not content.text:
            raise FetchError(f"{primary}; browser fallback returned no text")
        return content

    async def fetch_youtube(self, url: str) -> FetchedContent:
        """Channel / playlist / video -> one text block of titles + descriptions (Stage 6)."""
        from app.services.youtube import fetch_youtube
        for c in {id(self._client): self._client, id(self._insecure): self._insecure}.values():
            if c is not None:   # skip the EU cookie-consent interstitial
                c.cookies.set("CONSENT", "YES+cb", domain=".youtube.com")
                c.cookies.set("SOCS", "CAI", domain=".youtube.com")
        return await fetch_youtube(self, url)

    # ----- internals -----

    async def _request(self, url: str) -> httpx.Response:
        assert self._client is not None and self._insecure is not None, "use 'async with Fetcher(...)'"
        async with asyncio.timeout(self.timeout + 10):  # hard wall-clock cap (httpx timeouts are per-phase)
            try:
                return await self._client.get(url)
            except httpx.ConnectError as e:
                if "certificate" in str(e).lower():
                    return await self._insecure.get(url)
                raise

    async def _http_get(self, url: str) -> httpx.Response:
        host = urlsplit(url).hostname or ""
        last: FetchError | None = None
        for attempt in range(self.retries + 1):
            await self._limiter.wait(host)
            wait: float | None = None
            try:
                resp = await self._request(url)
            except (httpx.TimeoutException, TimeoutError):
                last = FetchError(f"timeout (>{self.timeout:.0f}s)")
            except httpx.HTTPError as e:
                last = FetchError(f"{type(e).__name__}: {e}"[:300])
            else:
                if resp.status_code < 400:
                    if len(resp.content) > MAX_DOWNLOAD_BYTES:
                        raise FetchError("response too large")
                    return resp
                if resp.status_code not in RETRY_STATUS or attempt >= self.retries:
                    raise FetchError(f"HTTP {resp.status_code}", fallback_ok=resp.status_code in BLOCK_STATUS)
                wait = _retry_after(resp)
            if attempt < self.retries:
                await asyncio.sleep(wait if wait is not None else backoff(attempt))
        assert last is not None
        raise last

    async def _get_browser(self):
        async with self._pw_lock:
            if self._browser is None:
                from playwright.async_api import async_playwright
                self._pw = await async_playwright().start()
                self._browser = await self._pw.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
            return self._browser

    async def _playwright_html(self, url: str) -> tuple[str, str]:
        async with self._pw_sem:
            browser = await self._get_browser()
            ctx = await browser.new_context(
                user_agent=USER_AGENT, locale="en-IN", ignore_https_errors=True,
                viewport={"width": 1366, "height": 900},
            )
            try:
                page = await ctx.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=int(self.timeout * 1500))
                try:
                    await page.wait_for_load_state("networkidle", timeout=8000)
                except Exception:
                    pass  # chatty pages never go idle; take what has rendered
                return await page.content(), page.url
            finally:
                await ctx.close()
