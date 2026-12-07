"""Write one CheckResult to the DB: source status, deduped notices, exam-date updates."""
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.enums import SourceStatus
from app.models import Application, Job, Notice, Source
from app.services.dedup import dedup_hash, has_identity
from app.services.pipeline import CheckResult


@dataclass
class PersistOutcome:
    new_ids: list[int] = field(default_factory=list)
    exam_updated: list[int] = field(default_factory=list)
    jobs_enqueued: int = 0
    skipped_no_identity: int = 0


async def persist_result(session_factory: async_sessionmaker, r: CheckResult,
                         *, now: datetime | None = None) -> PersistOutcome:
    out = PersistOutcome()
    if r.status is None or r.source_id is None:   # skipped
        return out

    async with session_factory() as s:
        src = await s.get(Source, r.source_id)
        if src is None:                            # deleted while the run was in progress
            return out
        src.last_checked_at = now or datetime.now(timezone.utc)
        src.last_status = r.status
        if r.status == SourceStatus.failed:
            src.consecutive_failures = (src.consecutive_failures or 0) + 1
            src.last_error = r.error
        else:
            src.consecutive_failures = 0
            src.last_error = None

        if r.status == SourceStatus.ok:
            # Same transaction as the inserts: the hash is only stored if the notices were.
            src.last_content_hash = r.content_hash
            for n in r.notices:
                if not has_identity(n.organization, n.designation):
                    out.skipped_no_identity += 1
                    continue
                h = dedup_hash(n.organization, n.designation, n.last_date, n.notice_link, n.notice_type.value)
                stmt = (
                    pg_insert(Notice)
                    .values(
                        source_id=src.id, dedup_hash=h, notice_type=n.notice_type, created_at=now or datetime.now(timezone.utc),
                        organization=n.organization, region=n.region,
                        designation=n.designation, vacancies=n.vacancies,
                        application_open_date=n.application_open_date, last_date=n.last_date,
                        exam_date=n.exam_date, application_link=n.application_link,
                        notice_link=n.notice_link, notification_pdf_url=n.notification_pdf_url,
                        raw_excerpt=n.raw_excerpt,
                    )
                    .on_conflict_do_nothing(index_elements=["dedup_hash"])
                    .returning(Notice.id)
                )
                new_id = (await s.execute(stmt)).scalar_one_or_none()
                if new_id is not None:
                    out.new_ids.append(new_id)
                    continue

                # Already known. The only thing we refresh is a newly revealed / changed exam date.
                existing = await s.scalar(select(Notice).where(Notice.dedup_hash == h))
                if existing is not None and n.region and not existing.region:
                    existing.region = n.region          # fill a gap; never overwrite
                if existing is not None and n.exam_date and existing.exam_date != n.exam_date:
                    existing.exam_date = n.exam_date
                    out.exam_updated.append(existing.id)
                    app_id = await s.scalar(select(Application.id).where(Application.notice_id == existing.id))
                    if app_id is not None:   # the job worker re-plans it
                        s.add(Job(type="regenerate_plan", payload={
                            "application_id": app_id, "notice_id": existing.id, "reason": "exam_date_changed"}))
                        out.jobs_enqueued += 1
        await s.commit()
    return out
