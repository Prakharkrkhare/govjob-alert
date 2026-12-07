"""Stage 7: applications ("I applied"), study plans and resources."""
from datetime import date, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import case, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import require_auth
from app.enums import ApplicationStatus, JobStatus, ResourceType, TaskType
from app.models import Application, Job, Notice, Resource, StudyPlanItem
from app.services.jobs import REPLAN, RESEARCH, enqueue
from app.services.settings_store import get_or_create_settings
from app.services.timeutil import today_local

router = APIRouter(prefix="/applications", tags=["applications"], dependencies=[Depends(require_auth)])


async def _run_jobs() -> None:
    from app.db import SessionLocal
    from app.services.jobs import process_jobs
    try:
        await process_jobs(SessionLocal, max_jobs=5)
    except Exception as e:      # the hourly cron retries anything left queued
        print(f"background jobs: {type(e).__name__}: {e}")


def kick_worker(bg: BackgroundTasks) -> None:
    """Start research right away instead of waiting for the hourly cron. Tests replace this."""
    bg.add_task(_run_jobs)


# ---------------------------------------------------------------- schemas

class ApplicationCreate(BaseModel):
    notice_id: int
    daily_hours: float | None = Field(None, gt=0, le=16)
    language: str | None = Field(None, min_length=1, max_length=32)
    exam_date: date | None = None
    applied_on: date | None = None


class ApplicationUpdate(BaseModel):
    daily_hours: float | None = Field(None, gt=0, le=16)
    language: str | None = Field(None, min_length=1, max_length=32)
    exam_date: date | None = None          # send null to go back to the notice's / estimated date


class NoticeBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    organization: str | None
    designation: str | None
    region: str | None
    last_date: date | None
    exam_date: date | None
    application_link: str | None
    notice_link: str | None
    notification_pdf_url: str | None


class Progress(BaseModel):
    total: int = 0
    done: int = 0
    overdue: int = 0


class ApplicationOut(BaseModel):
    id: int
    notice: NoticeBrief
    applied_on: date
    exam_date: date | None
    exam_date_is_estimated: bool
    days_left: int | None
    daily_hours: float
    language: str
    status: ApplicationStatus
    error: str | None
    exam_name: str | None
    plan_generated_at: datetime | None
    created_at: datetime
    progress: Progress
    today: list["PlanItemOut"] = []


class ResourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    topic: str
    type: ResourceType
    title: str
    url: str
    source_name: str | None
    snippet: str | None
    verified: bool


class PlanItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    application_id: int
    plan_date: date
    topic: str
    task_type: TaskType
    description: str
    hours: float | None
    resource_ids: list[int]
    done: bool


class SyllabusTopic(BaseModel):
    subject: str
    name: str
    weight: int = 2
    subtopics: list[str] = []


class SyllabusOut(BaseModel):
    exam_pattern: str | None = None
    basis: str | None = None
    topics: list[SyllabusTopic] = []
    sources: list[str] = []


class ApplicationDetail(ApplicationOut):
    syllabus: SyllabusOut | None
    resources: list[ResourceOut]
    plan: list[PlanItemOut]
    jobs_pending: int


class PlanItemUpdate(BaseModel):
    done: bool


class TodayItem(PlanItemOut):
    exam_name: str | None
    organization: str | None
    designation: str | None


# ---------------------------------------------------------------- helpers

async def _progress(s: AsyncSession, app_ids: list[int], today: date) -> dict[int, Progress]:
    if not app_ids:
        return {}
    rows = (await s.execute(
        select(StudyPlanItem.application_id, func.count(),
               func.sum(case((StudyPlanItem.done.is_(True), 1), else_=0)),
               func.sum(case(((StudyPlanItem.done.is_(False)) & (StudyPlanItem.plan_date < today), 1), else_=0)))
        .where(StudyPlanItem.application_id.in_(app_ids)).group_by(StudyPlanItem.application_id)
    )).all()
    return {aid: Progress(total=t, done=d or 0, overdue=o or 0) for aid, t, d, o in rows}


def _out(a: Application, n: Notice, prog: Progress | None, ref_day: date, cls=ApplicationOut, **extra):
    return cls(
        id=a.id, notice=NoticeBrief.model_validate(n), applied_on=a.applied_on, exam_date=a.exam_date,
        exam_date_is_estimated=a.exam_date_is_estimated,
        days_left=(a.exam_date - ref_day).days if a.exam_date else None,
        daily_hours=a.daily_hours, language=a.language, status=a.status, error=a.error, exam_name=a.exam_name,
        plan_generated_at=a.plan_generated_at, created_at=a.created_at, progress=prog or Progress(), **extra)


async def _get(s: AsyncSession, app_id: int) -> tuple[Application, Notice]:
    row = (await s.execute(select(Application, Notice).join(Notice, Notice.id == Application.notice_id)
                           .where(Application.id == app_id))).first()
    if row is None:
        raise HTTPException(404, "application not found")
    return row[0], row[1]


# ---------------------------------------------------------------- routes

@router.get("", response_model=list[ApplicationOut])
async def list_applications(session: AsyncSession = Depends(get_session)):
    today = today_local()
    rows = (await session.execute(
        select(Application, Notice).join(Notice, Notice.id == Application.notice_id)
        .order_by(Application.exam_date.asc().nulls_last(), Application.id.desc()))).all()
    prog = await _progress(session, [a.id for a, _ in rows], today)
    todays = (await session.scalars(select(StudyPlanItem).where(
        StudyPlanItem.plan_date == today, StudyPlanItem.application_id.in_([a.id for a, _ in rows]))
        .order_by(StudyPlanItem.id))).all() if rows else []
    by_app: dict[int, list] = {}
    for i in todays:
        by_app.setdefault(i.application_id, []).append(PlanItemOut.model_validate(i))
    return [_out(a, n, prog.get(a.id), today, today=by_app.get(a.id, [])) for a, n in rows]


@router.get("/today", response_model=list[TodayItem])
async def today_items(day: date | None = None, session: AsyncSession = Depends(get_session)):
    d = day or today_local()
    rows = (await session.execute(
        select(StudyPlanItem, Application.exam_name, Notice.organization, Notice.designation)
        .join(Application, Application.id == StudyPlanItem.application_id)
        .join(Notice, Notice.id == Application.notice_id)
        .where(StudyPlanItem.plan_date == d).order_by(Application.exam_date.asc().nulls_last(), StudyPlanItem.id))).all()
    return [TodayItem(**PlanItemOut.model_validate(i).model_dump(), exam_name=e, organization=o, designation=g)
            for i, e, o, g in rows]


@router.get("/by-notice", response_model=dict[int, int])
async def by_notice(ids: str = Query("", description="comma-separated notice ids"),
                    session: AsyncSession = Depends(get_session)):
    """{notice_id: application_id} for the given notices (the notices table shows 'Plan' instead of 'I applied')."""
    try:
        id_list = [int(x) for x in ids.split(",") if x.strip()][:500]
    except ValueError:
        raise HTTPException(422, "ids must be comma-separated integers")
    stmt = select(Application.notice_id, Application.id)
    if id_list:
        stmt = stmt.where(Application.notice_id.in_(id_list))
    return {nid: aid for nid, aid in (await session.execute(stmt)).all()}


@router.post("", response_model=ApplicationOut, status_code=201)
async def create_application(body: ApplicationCreate, bg: BackgroundTasks,
                             session: AsyncSession = Depends(get_session)):
    n = await session.get(Notice, body.notice_id)
    if n is None:
        raise HTTPException(404, "notice not found")
    existing = await session.scalar(select(Application.id).where(Application.notice_id == n.id))
    if existing is not None:
        raise HTTPException(409, f"already applied (application {existing})")
    st = await get_or_create_settings(session)
    today = today_local()
    a = Application(notice_id=n.id, applied_on=body.applied_on or today,
                    daily_hours=body.daily_hours or st.default_daily_hours,
                    language=(body.language or st.default_language).strip(),
                    exam_date=body.exam_date, exam_date_is_estimated=False, status=ApplicationStatus.queued)
    session.add(a)
    await session.flush()
    enqueue(session, RESEARCH, {"application_id": a.id})
    await session.commit()
    await session.refresh(a)
    kick_worker(bg)
    return _out(a, n, None, today)


@router.get("/{app_id}", response_model=ApplicationDetail)
async def get_application(app_id: int, session: AsyncSession = Depends(get_session)):
    today = today_local()
    a, n = await _get(session, app_id)
    resources = (await session.scalars(select(Resource).where(Resource.application_id == a.id)
                                       .order_by(Resource.topic, Resource.id))).all()
    plan = (await session.scalars(select(StudyPlanItem).where(StudyPlanItem.application_id == a.id)
                                  .order_by(StudyPlanItem.plan_date, StudyPlanItem.id))).all()
    pending = await session.scalar(select(func.count()).select_from(Job).where(
        Job.status.in_([JobStatus.queued, JobStatus.running]),
        Job.payload["application_id"].as_integer() == a.id)) or 0
    prog = (await _progress(session, [a.id], today)).get(a.id)
    return _out(a, n, prog, today, cls=ApplicationDetail,
                syllabus=SyllabusOut.model_validate(a.syllabus) if a.syllabus else None,
                resources=[ResourceOut.model_validate(r) for r in resources],
                plan=[PlanItemOut.model_validate(p) for p in plan], jobs_pending=pending,
                today=[PlanItemOut.model_validate(p) for p in plan if p.plan_date == today])


@router.patch("/{app_id}", response_model=ApplicationOut)
async def update_application(app_id: int, body: ApplicationUpdate, bg: BackgroundTasks,
                             session: AsyncSession = Depends(get_session)):
    today = today_local()
    a, n = await _get(session, app_id)
    data = body.model_dump(exclude_unset=True)
    replan = False
    if "daily_hours" in data and data["daily_hours"] and data["daily_hours"] != a.daily_hours:
        a.daily_hours, replan = data["daily_hours"], True
    if "language" in data and data["language"]:
        a.language = data["language"].strip()
    if "exam_date" in data:
        if data["exam_date"] is None:
            a.exam_date, a.exam_date_is_estimated = None, True      # planner falls back to notice / estimate
        else:
            if data["exam_date"] <= today:
                raise HTTPException(422, "exam date must be in the future")
            a.exam_date, a.exam_date_is_estimated = data["exam_date"], False
        replan = True
    if replan:
        enqueue(session, REPLAN, {"application_id": a.id, "reason": "settings_changed"})
    await session.commit()
    if replan:
        kick_worker(bg)
    prog = (await _progress(session, [a.id], today)).get(a.id)
    return _out(a, n, prog, today)


@router.post("/{app_id}/regenerate", response_model=ApplicationOut)
async def regenerate(app_id: int, bg: BackgroundTasks, research: bool = False,
                     session: AsyncSession = Depends(get_session)):
    """research=false: re-plan from today with the stored syllabus. research=true: search + LLM again."""
    today = today_local()
    a, n = await _get(session, app_id)
    enqueue(session, RESEARCH if research else REPLAN, {"application_id": a.id, "reason": "manual"})
    if research or a.status == ApplicationStatus.failed:
        a.status, a.error = ApplicationStatus.queued, None
    await session.commit()
    kick_worker(bg)
    prog = (await _progress(session, [a.id], today)).get(a.id)
    return _out(a, n, prog, today)


@router.delete("/{app_id}", status_code=204)
async def delete_application(app_id: int, session: AsyncSession = Depends(get_session)):
    a, _ = await _get(session, app_id)
    await session.execute(delete(Job).where(Job.status == JobStatus.queued,
                                            Job.payload["application_id"].as_integer() == a.id))
    await session.delete(a)
    await session.commit()


@router.patch("/plan-items/{item_id}", response_model=PlanItemOut)
async def update_plan_item(item_id: int, body: PlanItemUpdate, session: AsyncSession = Depends(get_session)):
    item = await session.get(StudyPlanItem, item_id)
    if item is None:
        raise HTTPException(404, "plan item not found")
    item.done = body.done
    await session.commit()
    return PlanItemOut.model_validate(item)


ApplicationOut.model_rebuild()
ApplicationDetail.model_rebuild()
