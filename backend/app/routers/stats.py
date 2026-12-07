from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_config
from app.db import get_session
from app.deps import require_auth
from app.enums import NoticeType
from app.models import Notice, RunLog, Source
from app.schemas import Page
from app.services.common import FAILING_THRESHOLD
from app.services.settings_store import get_or_create_settings
from app.services.timeutil import today_local

router = APIRouter(tags=["dashboard"], dependencies=[Depends(require_auth)])


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    started_at: datetime
    finished_at: datetime | None
    sources_checked: int
    new_notices: int
    failures: int
    details: dict | None


class SourceStats(BaseModel):
    total: int
    active: int
    paused: int
    failing: int


class NoticeStats(BaseModel):
    total: int
    open: int          # recruitment notices whose last date has not passed
    closing_7d: int    # ... closing within the next 7 days
    new_7d: int        # recruitment notices first seen in the last 7 days


class Stats(BaseModel):
    sources: SourceStats
    notices: NoticeStats
    last_run: RunOut | None
    check_hour: int
    timezone: str
    today: date


@router.get("/stats", response_model=Stats)
async def stats(session: AsyncSession = Depends(get_session)) -> Stats:
    today = today_local()
    s = (await session.execute(select(
        func.count(),
        func.count().filter(Source.active.is_(True)),
        func.count().filter(Source.active.is_(False)),
        func.count().filter(Source.consecutive_failures >= FAILING_THRESHOLD),
    ))).one()
    rec = Notice.notice_type == NoticeType.recruitment
    n = (await session.execute(select(
        func.count(),
        func.count().filter(rec, Notice.last_date >= today),
        func.count().filter(rec, Notice.last_date >= today, Notice.last_date <= today + timedelta(days=7)),
        func.count().filter(rec, Notice.created_at >= datetime.now(timezone.utc) - timedelta(days=7)),
    ))).one()
    last = await session.scalar(select(RunLog).order_by(RunLog.id.desc()).limit(1))
    st = await get_or_create_settings(session)
    return Stats(
        sources=SourceStats(total=s[0], active=s[1], paused=s[2], failing=s[3]),
        notices=NoticeStats(total=n[0], open=n[1], closing_7d=n[2], new_7d=n[3]),
        last_run=RunOut.model_validate(last) if last else None,
        check_hour=st.check_hour, timezone=get_config().timezone, today=today,
    )


@router.get("/runs", response_model=Page[RunOut])
async def list_runs(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                    session: AsyncSession = Depends(get_session)) -> Page[RunOut]:
    total = await session.scalar(select(func.count()).select_from(RunLog)) or 0
    rows = (await session.scalars(
        select(RunLog).order_by(RunLog.id.desc()).offset((page - 1) * page_size).limit(page_size))).all()
    return Page[RunOut](items=[RunOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/runs/{run_id}", response_model=RunOut)
async def get_run(run_id: int, session: AsyncSession = Depends(get_session)) -> RunLog:
    row = await session.get(RunLog, run_id)
    if row is None:
        raise HTTPException(404, "Run not found")
    return row
