import re
from datetime import date

from pydantic import BaseModel, ConfigDict, field_validator

from app.enums import NoticeType

_NULLISH = {"", "null", "none", "n/a", "na", "nil", "-", "--", "not mentioned", "not specified",
            "not available", "unknown", "tbd"}


def _clean_str(v) -> str | None:
    if v is None:
        return None
    s = v if isinstance(v, str) else str(v)
    s = s.strip()
    return None if s.lower() in _NULLISH else s


_TYPE_ALIASES = {
    "recruitment": NoticeType.recruitment, "job": NoticeType.recruitment, "vacancy": NoticeType.recruitment,
    "result": NoticeType.result, "merit_list": NoticeType.result,
    "admit_card": NoticeType.admit_card, "admitcard": NoticeType.admit_card, "hall_ticket": NoticeType.admit_card,
    "exam_date_change": NoticeType.exam_date_change, "exam_date": NoticeType.exam_date_change,
    "exam_schedule": NoticeType.exam_date_change,
    "other": NoticeType.other,
}


class ExtractedNotice(BaseModel):
    """One notice as returned by the LLM. Junk values are coerced to None (never invented)."""
    model_config = ConfigDict(extra="ignore")

    notice_type: NoticeType = NoticeType.recruitment
    organization: str | None = None
    region: str | None = None
    designation: str | None = None
    vacancies: int | None = None
    application_open_date: date | None = None
    last_date: date | None = None
    exam_date: date | None = None
    application_link: str | None = None
    notice_link: str | None = None
    notification_pdf_url: str | None = None
    raw_excerpt: str | None = None

    @field_validator("organization", "region", "designation", "raw_excerpt", mode="before")
    @classmethod
    def _strings(cls, v):
        return _clean_str(v)

    @field_validator("notice_type", mode="before")
    @classmethod
    def _type(cls, v):
        if isinstance(v, NoticeType):
            return v
        if v is None or not str(v).strip():
            return NoticeType.recruitment          # key missing
        key = re.sub(r"[\s\-]+", "_", str(v).strip().lower())
        return _TYPE_ALIASES.get(key, NoticeType.other)  # unrecognised label -> other (never alerts by default)

    @field_validator("vacancies", mode="before")
    @classmethod
    def _vacancies(cls, v):
        if v is None or isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return int(v) if v > 0 and v == int(v) else None
        s = str(v).strip().replace(",", "").replace(" ", "")
        return int(s) if re.fullmatch(r"\d+", s) and int(s) > 0 else None

    @field_validator("application_open_date", "last_date", "exam_date", mode="before")
    @classmethod
    def _dates(cls, v):
        if isinstance(v, date):
            return v
        s = _clean_str(v)
        m = re.match(r"^(\d{4}-\d{2}-\d{2})", s or "")
        if not m:
            return None
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            return None

    @field_validator("application_link", "notice_link", "notification_pdf_url", mode="before")
    @classmethod
    def _urls(cls, v):
        s = _clean_str(v)
        return s if s and re.fullmatch(r"https?://\S+", s) else None


class ExtractionResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    notices: list[ExtractedNotice]
