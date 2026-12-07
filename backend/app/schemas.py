from datetime import datetime
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from app.enums import SourceStatus, SourceType
from app.services.common import FAILING_THRESHOLD, clean_keywords
from app.services.url_utils import normalize_url

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


class LoginRequest(BaseModel):
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class SourceCreate(BaseModel):
    url: str
    label: str | None = None
    keywords: list[str] = Field(default_factory=list)
    type: SourceType | None = None  # optional override; auto-detected when omitted
    active: bool = True

    @field_validator("url")
    @classmethod
    def _url(cls, v: str) -> str:
        return normalize_url(v)

    @field_validator("keywords")
    @classmethod
    def _kw(cls, v: list[str]) -> list[str]:
        return clean_keywords(v)


class SourceUpdate(BaseModel):
    url: str | None = None
    label: str | None = None
    keywords: list[str] | None = None
    type: SourceType | None = None
    active: bool | None = None

    @field_validator("url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return normalize_url(v) if v is not None else None

    @field_validator("keywords")
    @classmethod
    def _kw(cls, v: list[str] | None) -> list[str] | None:
        return clean_keywords(v) if v is not None else None


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    url: str
    label: str
    type: SourceType
    keywords: list[str]
    active: bool
    last_checked_at: datetime | None
    last_status: SourceStatus | None
    last_error: str | None
    consecutive_failures: int
    baseline_done: bool
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def failing(self) -> bool:
        return self.consecutive_failures >= FAILING_THRESHOLD


class BulkImportRequest(BaseModel):
    text: str
    # True: first check sends one digest of currently-open notices per source.
    # False: first check saves everything silently and sends nothing.
    send_initial: bool = True


class InvalidRow(BaseModel):
    line: int
    value: str
    reason: str


class BulkImportResult(BaseModel):
    added: int
    skipped: int
    invalid: int
    added_urls: list[str]
    skipped_urls: list[str]
    invalid_rows: list[InvalidRow]
