"""fetch -> (skip if unchanged) -> extract. Never raises per source; never writes to the DB (Stage 3 persists)."""
import asyncio
import inspect
import time
from collections.abc import Callable, Iterable

from pydantic import BaseModel, Field

from app.enums import SourceStatus, SourceType
from app.llm.base import LLMError, LLMProvider
from app.services.extraction import ExtractionError, extract_notices
from app.services.extraction_models import ExtractedNotice
from app.services.fetcher import FetchError, Fetcher


class SourceInput(BaseModel):
    id: int | None = None
    url: str
    type: SourceType
    keywords: list[str] = Field(default_factory=list)
    last_content_hash: str | None = None

    @classmethod
    def from_orm(cls, s) -> "SourceInput":
        return cls(id=s.id, url=s.url, type=s.type, keywords=list(s.keywords or []),
                   last_content_hash=s.last_content_hash)


class CheckResult(BaseModel):
    source_id: int | None = None
    url: str
    type: SourceType
    status: SourceStatus | None = None       # None => skipped
    skipped_reason: str | None = None
    error: str | None = None
    method: str | None = None
    content_hash: str | None = None
    text_chars: int = 0
    llm_called: bool = False
    filtered_out: int = 0
    warnings: list[str] = Field(default_factory=list)
    notices: list[ExtractedNotice] = Field(default_factory=list)
    elapsed_seconds: float = 0.0


async def check_source(
    src: SourceInput, fetcher: Fetcher, llm: LLMProvider, llm_sem: asyncio.Semaphore | None = None,
    *, force: bool = False, max_chars: int = 40000,
) -> CheckResult:
    t0 = time.monotonic()
    res = CheckResult(source_id=src.id, url=src.url, type=src.type)
    try:
        if src.type == SourceType.youtube:
            content = await fetcher.fetch_youtube(src.url)
        else:
            content = await fetcher.fetch(src.url)
        res.method, res.content_hash, res.text_chars = content.method, content.content_hash, len(content.text)

        if not force and src.last_content_hash == content.content_hash:
            res.status = SourceStatus.unchanged          # no LLM call
            return res

        sem = llm_sem or asyncio.Semaphore(1)
        async with sem:
            res.llm_called = True
            outcome = await extract_notices(llm, content, src.keywords, max_chars=max_chars)
        res.notices, res.warnings, res.filtered_out = outcome.notices, outcome.warnings, outcome.filtered_out
        res.status = SourceStatus.ok
    except (FetchError, ExtractionError, LLMError) as e:
        res.status, res.error = SourceStatus.failed, str(e)[:500]
    except Exception as e:  # a bug or odd page must never take down the run
        res.status, res.error = SourceStatus.failed, f"{type(e).__name__}: {e}"[:500]
    finally:
        res.elapsed_seconds = round(time.monotonic() - t0, 2)
    return res


async def check_many(
    sources: Iterable[SourceInput], fetcher: Fetcher, llm: LLMProvider, *,
    concurrency: int = 10, llm_concurrency: int = 3, force: bool = False, max_chars: int = 40000,
    on_result: Callable[[CheckResult], object] | None = None,   # may be sync or async
) -> list[CheckResult]:
    sem = asyncio.Semaphore(concurrency)
    llm_sem = asyncio.Semaphore(llm_concurrency)

    async def run(s: SourceInput) -> CheckResult:
        async with sem:
            r = await check_source(s, fetcher, llm, llm_sem, force=force, max_chars=max_chars)
        if on_result:
            out = on_result(r)
            if inspect.isawaitable(out):
                await out
        return r

    return await asyncio.gather(*(run(s) for s in sources))
