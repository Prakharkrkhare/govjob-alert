from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import require_auth
from app.enums import NoticeType
from app.models import Notice, Source
from app.schemas import Page
from app.services.timeutil import today_local

router = APIRouter(prefix="/notices", tags=["notices"], dependencies=[Depends(require_auth)])

_SORTS = {
    "created_at": Notice.created_at, "last_date": Notice.last_date, "application_open_date": Notice.application_open_date,
    "organization": Notice.organization, "region": Notice.region, "id": Notice.id,
}
SortField = Literal["created_at", "last_date", "application_open_date", "organization", "region", "id"]


class NoticeOut(BaseModel):
    id: int
    source_id: int | None
    source_label: str | None
    source_url: str | None
    notice_type: NoticeType
    organization: str | None
    region: str | None
    designation: str | None
    vacancies: int | None
    application_open_date: date | None
    last_date: date | None
    exam_date: date | None
    application_link: str | None
    notice_link: str | None
    notification_pdf_url: str | None
    created_at: datetime
    notified_at: datetime | None
    baseline_skipped: bool


class FacetValue(BaseModel):
    value: str
    count: int


class Facets(BaseModel):
    regions: list[FacetValue]
    organizations: list[FacetValue]


@router.get("", response_model=Page[NoticeOut])
async def list_notices(
    q: str | None = None,
    region: str | None = None,
    organization: str | None = None,
    type_: NoticeType | None = Query(None, alias="type"),
    source_id: int | None = None,
    closing_within_days: int | None = Query(None, ge=0, le=365),
    open_only: bool | None = None,
    sort: SortField = "created_at",
    order: Literal["asc", "desc"] = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
) -> Page[NoticeOut]:
    today = today_local()
    conds = []
    if q:
        conds.append(or_(*(c.icontains(q, autoescape=True) for c in (Notice.organization, Notice.designation, Notice.region))))
    if region:
        conds.append(Notice.region.icontains(region, autoescape=True))     # region can be "SCR, SWR"
    if organization:
        conds.append(Notice.organization.icontains(organization, autoescape=True))
    if type_:
        conds.append(Notice.notice_type == type_)
    if source_id is not None:
        conds.append(Notice.source_id == source_id)
    if closing_within_days is not None:
        conds.append(Notice.last_date.is_not(None))
        conds.append(Notice.last_date >= today)
        conds.append(Notice.last_date <= today + timedelta(days=closing_within_days))
    if open_only:
        conds.append(or_(Notice.last_date.is_(None), Notice.last_date >= today))

    total = await session.scalar(select(func.count()).select_from(Notice).where(*conds)) or 0
    col = _SORTS[sort]
    ordering = (col.asc() if order == "asc" else col.desc()).nulls_last()
    rows = (await session.execute(
        select(Notice, Source.label, Source.url).outerjoin(Source, Source.id == Notice.source_id)
        .where(*conds).order_by(ordering, Notice.id.desc()).offset((page - 1) * page_size).limit(page_size)
    )).all()
    items = [NoticeOut(source_label=label, source_url=url, **{
        k: getattr(n, k) for k in NoticeOut.model_fields if k not in ("source_label", "source_url")})
        for n, label, url in rows]
    return Page[NoticeOut](items=items, total=total, page=page, page_size=page_size)


@router.get("/facets", response_model=Facets)
async def facets(session: AsyncSession = Depends(get_session)) -> Facets:
    """Values for the region / organization filter dropdowns."""
    async def top(col):
        rows = (await session.execute(
            select(col, func.count()).where(col.is_not(None)).group_by(col).order_by(func.count().desc(), col).limit(200)
        )).all()
        return [FacetValue(value=v, count=c) for v, c in rows]
    return Facets(regions=await top(Notice.region), organizations=await top(Notice.organization))
