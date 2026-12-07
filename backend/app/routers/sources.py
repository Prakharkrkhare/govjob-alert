import asyncio
import csv
import io
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_config
from app.db import get_session
from app.deps import require_auth
from app.enums import SourceStatus, SourceType
from app.llm import LLMError, get_llm
from app.notify import NotifyError, get_email_sender, get_telegram_sender
from app.notify.channels import build_channels
from app.models import Source
from app.schemas import (
    BulkImportRequest, BulkImportResult, Page, SourceCreate, SourceOut, SourceUpdate,
)
from app.services.bulk import bulk_import, parse_bulk
from app.services.common import FAILING_THRESHOLD
from app.services.fetcher import Fetcher
from app.services.notifier import send_current_openings
from app.services.settings_store import get_or_create_settings
from app.services.pipeline import CheckResult, SourceInput, check_source
from app.services.url_utils import default_label, detect_source_type

router = APIRouter(prefix="/sources", tags=["sources"], dependencies=[Depends(require_auth)])

_SORTS = {
    "created_at": Source.created_at,
    "label": Source.label,
    "url": Source.url,
    "type": Source.type,
    "last_checked_at": Source.last_checked_at,
    "consecutive_failures": Source.consecutive_failures,
}
SortField = Literal["created_at", "label", "url", "type", "last_checked_at", "consecutive_failures"]
_MAX_UPLOAD = 2 * 1024 * 1024


async def _get_or_404(session: AsyncSession, source_id: int) -> Source:
    src = await session.get(Source, source_id)
    if src is None:
        raise HTTPException(404, "Source not found")
    return src


# ---- list / create ---------------------------------------------------------------------------

@router.get("", response_model=Page[SourceOut])
async def list_sources(
    q: str | None = None,
    type_: SourceType | None = Query(None, alias="type"),
    active: bool | None = None,
    last_status: SourceStatus | None = None,
    failing: bool | None = None,
    sort: SortField = "created_at",
    order: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
) -> Page[SourceOut]:
    conds = []
    if q:
        conds.append(or_(Source.url.icontains(q, autoescape=True), Source.label.icontains(q, autoescape=True)))
    if type_:
        conds.append(Source.type == type_)
    if active is not None:
        conds.append(Source.active == active)
    if last_status:
        conds.append(Source.last_status == last_status)
    if failing is not None:
        conds.append(Source.consecutive_failures >= FAILING_THRESHOLD if failing
                     else Source.consecutive_failures < FAILING_THRESHOLD)

    total = await session.scalar(select(func.count()).select_from(Source).where(*conds)) or 0
    col = _SORTS[sort]
    ordering = (col.asc() if order == "asc" else col.desc()).nulls_last()
    rows = (await session.scalars(
        select(Source).where(*conds).order_by(ordering, Source.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )).all()
    return Page[SourceOut](items=[SourceOut.model_validate(r) for r in rows],
                           total=total, page=page, page_size=page_size)


@router.post("", response_model=SourceOut, status_code=201)
async def create_source(body: SourceCreate, session: AsyncSession = Depends(get_session)) -> Source:
    src = Source(
        url=body.url,
        label=(body.label or "").strip() or default_label(body.url),
        type=body.type or detect_source_type(body.url),
        keywords=body.keywords,
        active=body.active,
    )
    session.add(src)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "A source with this URL already exists")
    await session.refresh(src)
    return src


# ---- bulk + export (declared before /{source_id}) ---------------------------------------------

@router.post("/bulk", response_model=BulkImportResult)
async def bulk_from_text(body: BulkImportRequest, session: AsyncSession = Depends(get_session)):
    return await bulk_import(session, parse_bulk(body.text), send_initial=body.send_initial)


@router.post("/bulk/upload", response_model=BulkImportResult)
async def bulk_from_csv(file: UploadFile = File(...), send_initial: bool = Form(True),
                        session: AsyncSession = Depends(get_session)):
    raw = await file.read(_MAX_UPLOAD + 1)
    if len(raw) > _MAX_UPLOAD:
        raise HTTPException(413, "File too large (max 2 MB)")
    return await bulk_import(session, parse_bulk(raw.decode("utf-8-sig", errors="replace")), send_initial=send_initial)


@router.get("/export.csv")
async def export_csv(session: AsyncSession = Depends(get_session)) -> Response:
    rows = (await session.scalars(select(Source).order_by(Source.id))).all()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["url", "label", "keywords", "type", "active", "last_checked_at",
                "last_status", "consecutive_failures", "last_error"])
    for s in rows:
        w.writerow([s.url, s.label, ";".join(s.keywords or []), s.type.value, s.active,
                    s.last_checked_at.isoformat() if s.last_checked_at else "",
                    s.last_status.value if s.last_status else "", s.consecutive_failures, s.last_error or ""])
    return Response(buf.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="sources.csv"'})


# ---- single source ----------------------------------------------------------------------------

@router.get("/{source_id}", response_model=SourceOut)
async def get_source(source_id: int, session: AsyncSession = Depends(get_session)) -> Source:
    return await _get_or_404(session, source_id)


@router.patch("/{source_id}", response_model=SourceOut)
async def update_source(source_id: int, body: SourceUpdate, session: AsyncSession = Depends(get_session)) -> Source:
    src = await _get_or_404(session, source_id)
    data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}

    if "url" in data and data["url"] != src.url:
        data.setdefault("type", detect_source_type(data["url"]))
        src.last_content_hash = None          # force a fresh LLM pass on the new URL
        src.consecutive_failures = 0
        src.last_status = None
        src.last_error = None
    if "label" in data and not data["label"].strip():
        data["label"] = default_label(data.get("url", src.url))

    for k, v in data.items():
        setattr(src, k, v)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "A source with this URL already exists")
    await session.refresh(src)
    return src


@router.post("/{source_id}/test-now", response_model=CheckResult)
async def test_now(source_id: int, session: AsyncSession = Depends(get_session)) -> CheckResult:
    """Dry run: fetch + extract right now. Ignores the stored hash; writes nothing; sends nothing."""
    src = await _get_or_404(session, source_id)
    try:
        llm = get_llm()
    except LLMError as e:
        raise HTTPException(503, f"LLM not configured: {e}")
    async with llm, Fetcher.from_config() as fetcher:
        return await check_source(
            SourceInput.from_orm(src), fetcher, llm, asyncio.Semaphore(1),
            force=True, max_chars=get_config().max_content_chars,
        )


@router.post("/{source_id}/resend-current")
async def resend_current(source_id: int, session: AsyncSession = Depends(get_session)) -> dict:
    """Send the baseline digest (currently-open notices, max 20 + "+N more") again, on demand."""
    src = await _get_or_404(session, source_id)
    st = await get_or_create_settings(session)
    channels, problems = build_channels(st, get_email_sender, get_telegram_sender)
    if not channels:
        raise HTTPException(400, "; ".join(problems) or "No notification channel configured (set notify_email or notify_telegram)")
    cfg = get_config()
    today = datetime.now(ZoneInfo(cfg.timezone)).date()
    try:
        return await send_current_openings(session, src, channels, today=today, dashboard_url=cfg.dashboard_url)
    except NotifyError as e:
        raise HTTPException(502, str(e))
    finally:
        for ch in channels:
            await ch.aclose()


@router.post("/{source_id}/pause", response_model=SourceOut)
async def pause_source(source_id: int, session: AsyncSession = Depends(get_session)) -> Source:
    src = await _get_or_404(session, source_id)
    src.active = False
    await session.commit()
    await session.refresh(src)
    return src


@router.post("/{source_id}/resume", response_model=SourceOut)
async def resume_source(source_id: int, session: AsyncSession = Depends(get_session)) -> Source:
    src = await _get_or_404(session, source_id)
    src.active = True
    await session.commit()
    await session.refresh(src)
    return src


@router.delete("/{source_id}", status_code=204)
async def delete_source(source_id: int, session: AsyncSession = Depends(get_session)) -> Response:
    src = await _get_or_404(session, source_id)
    await session.delete(src)
    await session.commit()
    return Response(status_code=204)
