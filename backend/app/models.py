from datetime import date, datetime

from sqlalchemy import (
    ARRAY, Boolean, CheckConstraint, Date, DateTime, Enum, Float, ForeignKey,
    Index, Integer, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.enums import (
    ApplicationStatus, JobStatus, NoticeType, ResourceType, SourceStatus, SourceType,
    TaskType,
)


class Base(DeclarativeBase):
    pass


def _enum(e: type, name: str) -> Enum:
    # VARCHAR (non-native) enums keep migrations simple; stored as the enum *values*.
    return Enum(e, name=name, native_enum=False, length=20, values_callable=lambda x: [m.value for m in x])


def _now():
    return mapped_column(DateTime(timezone=True), server_default=func.now())


class Source(Base):
    __tablename__ = "sources"
    __table_args__ = (Index("ix_sources_active", "active"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(Text, unique=True)
    label: Mapped[str] = mapped_column(Text)
    type: Mapped[SourceType] = mapped_column(_enum(SourceType, "source_type"))
    keywords: Mapped[list[str]] = mapped_column(ARRAY(Text), server_default=text("'{}'"), default=list)
    active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_status: Mapped[SourceStatus | None] = mapped_column(_enum(SourceStatus, "source_status"))
    last_error: Mapped[str | None] = mapped_column(Text)
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    last_content_hash: Mapped[str | None] = mapped_column(String(64))
    # Baseline: the first successful check of a source sends ONE digest of currently-open notices.
    baseline_done: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    baseline_silent: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # bulk import send_initial=false
    created_at: Mapped[datetime] = _now()


class Notice(Base):
    __tablename__ = "notices"
    __table_args__ = (
        Index("ix_notices_source_id", "source_id"),
        Index("ix_notices_last_date", "last_date"),
        Index("ix_notices_notified_at", "notified_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # SET NULL: deleting a source must not wipe notices/applications already created from it.
    source_id: Mapped[int | None] = mapped_column(ForeignKey("sources.id", ondelete="SET NULL"))
    dedup_hash: Mapped[str] = mapped_column(String(64), unique=True)
    notice_type: Mapped[NoticeType] = mapped_column(
        _enum(NoticeType, "notice_type"), default=NoticeType.recruitment, server_default=NoticeType.recruitment.value)
    organization: Mapped[str | None] = mapped_column(Text)
    region: Mapped[str | None] = mapped_column(Text)
    designation: Mapped[str | None] = mapped_column(Text)
    vacancies: Mapped[int | None] = mapped_column(Integer)
    application_open_date: Mapped[date | None] = mapped_column(Date)
    last_date: Mapped[date | None] = mapped_column(Date)
    exam_date: Mapped[date | None] = mapped_column(Date)
    application_link: Mapped[str | None] = mapped_column(Text)
    notice_link: Mapped[str | None] = mapped_column(Text)
    notification_pdf_url: Mapped[str | None] = mapped_column(Text)
    syllabus_text: Mapped[str | None] = mapped_column(Text)
    raw_excerpt: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = _now()
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    baseline_skipped: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))  # saved, never alerts


class RunLog(Base):
    __tablename__ = "run_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    started_at: Mapped[datetime] = _now()
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sources_checked: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    new_notices: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    failures: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    details: Mapped[dict | None] = mapped_column(JSONB)


class AppSettings(Base):
    """Single-row table (id is always 1)."""
    __tablename__ = "settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_settings_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1, server_default=text("1"))
    notify_email: Mapped[str | None] = mapped_column(Text)
    notify_telegram: Mapped[str | None] = mapped_column(Text)   # Telegram chat id of your private chat with the bot
    digest_mode: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"))
    notify_other_types: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    check_hour: Mapped[int] = mapped_column(Integer, default=8, server_default=text("8"))
    daily_reminders: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    default_daily_hours: Mapped[float] = mapped_column(Float, default=2.0, server_default=text("2"))
    default_language: Mapped[str] = mapped_column(String(32), default="English", server_default="English")


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(primary_key=True)
    notice_id: Mapped[int] = mapped_column(ForeignKey("notices.id", ondelete="CASCADE"), unique=True)
    applied_on: Mapped[date] = mapped_column(Date)
    exam_date: Mapped[date | None] = mapped_column(Date)
    exam_date_is_estimated: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    daily_hours: Mapped[float] = mapped_column(Float)
    language: Mapped[str] = mapped_column(String(32))
    status: Mapped[ApplicationStatus] = mapped_column(
        _enum(ApplicationStatus, "application_status"), default=ApplicationStatus.queued,
        server_default=ApplicationStatus.queued.value,
    )
    error: Mapped[str | None] = mapped_column(Text)
    # Stage 7: research output
    exam_name: Mapped[str | None] = mapped_column(Text)
    syllabus: Mapped[dict | None] = mapped_column(JSONB)          # {"exam_pattern", "topics": [...], "sources": [...]}
    plan_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _now()


class Resource(Base):
    __tablename__ = "resources"
    __table_args__ = (Index("ix_resources_application_id", "application_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    topic: Mapped[str] = mapped_column(Text)
    type: Mapped[ResourceType] = mapped_column(_enum(ResourceType, "resource_type"))
    title: Mapped[str] = mapped_column(Text)
    url: Mapped[str] = mapped_column(Text)
    source_name: Mapped[str | None] = mapped_column(Text)
    snippet: Mapped[str | None] = mapped_column(Text)
    verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))


class StudyPlanItem(Base):
    __tablename__ = "study_plan_items"
    __table_args__ = (Index("ix_plan_app_date", "application_id", "plan_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id", ondelete="CASCADE"))
    plan_date: Mapped[date] = mapped_column(Date)
    topic: Mapped[str] = mapped_column(Text)
    task_type: Mapped[TaskType] = mapped_column(_enum(TaskType, "task_type"))
    description: Mapped[str] = mapped_column(Text)
    resource_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), server_default=text("'{}'"), default=list)
    done: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    hours: Mapped[float | None] = mapped_column(Float)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_created", "status", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(50))
    payload: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"), default=dict)
    status: Mapped[JobStatus] = mapped_column(
        _enum(JobStatus, "job_status"), default=JobStatus.queued, server_default=JobStatus.queued.value
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    created_at: Mapped[datetime] = _now()
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class Delivery(Base):
    """Ledger of digests already delivered, one row per (digest key, channel).

    Lets a retry skip the channels that already succeeded, so a Telegram failure never re-sends the email.
    Telegram digests that span several messages are tracked per part ("<key>:p<n>")."""
    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("key", "channel", name="uq_deliveries_key_channel"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(Text)
    channel: Mapped[str] = mapped_column(String(20))
    sent_at: Mapped[datetime] = _now()
