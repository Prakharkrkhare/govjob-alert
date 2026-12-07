import re

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import require_auth
from app.notify.telegram import CHAT_ID_RE
from app.services.settings_store import get_or_create_settings

router = APIRouter(prefix="/settings", tags=["settings"], dependencies=[Depends(require_auth)])

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SettingsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    notify_email: str | None
    notify_telegram: str | None
    digest_mode: bool
    notify_other_types: bool
    check_hour: int
    daily_reminders: bool
    default_daily_hours: float
    default_language: str


class SettingsUpdate(BaseModel):
    """Only the fields you send are changed. Send null/"" for notify_email / notify_telegram to clear."""
    notify_email: str | None = None
    notify_telegram: str | None = None
    digest_mode: bool = True
    notify_other_types: bool = False   # also alert results / admit cards / ... (separate digest)
    check_hour: int = Field(8, ge=0, le=23)              # IST hour of day
    daily_reminders: bool = False
    default_daily_hours: float = Field(2.0, gt=0, le=16)
    default_language: str = Field("English", min_length=1, max_length=32)

    @field_validator("notify_email")
    @classmethod
    def _email(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v:
            return None
        if not _EMAIL.match(v):
            raise ValueError("not a valid email address")
        return v

    @field_validator("notify_telegram")
    @classmethod
    def _tg(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if v and not CHAT_ID_RE.match(v):
            raise ValueError("must be the numeric chat id (run: python -m app.cli telegram-chat --save)")
        return v or None


@router.get("", response_model=SettingsOut)
async def get_settings(session: AsyncSession = Depends(get_session)):
    return await get_or_create_settings(session)


@router.patch("", response_model=SettingsOut)
async def update_settings(body: SettingsUpdate, session: AsyncSession = Depends(get_session)):
    st = await get_or_create_settings(session)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(st, k, v)
    await session.commit()
    await session.refresh(st)
    return st
