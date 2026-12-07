from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def asyncpg_url(v: str) -> str:
    """Accept the URL hosted Postgres providers hand out (Neon, Render, Supabase, Heroku):
    - postgres:// / postgresql://  -> postgresql+asyncpg://
    - sslmode=require             -> ssl=require  (asyncpg does not understand libpq's sslmode)
    - channel_binding=...         -> dropped      (libpq-only option)"""
    v = v.strip()
    for prefix in ("postgres://", "postgresql://"):
        if v.startswith(prefix):
            v = "postgresql+asyncpg://" + v[len(prefix):]
            break
    parts = urlsplit(v)
    if not parts.query:
        return v
    q = []
    for k, val in parse_qsl(parts.query, keep_blank_values=True):
        if k == "channel_binding":
            continue
        if k == "sslmode":
            k, val = "ssl", ("require" if val in ("require", "verify-ca", "verify-full") else val)
        q.append((k, val))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), parts.fragment))


class AppConfig(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # core
    database_url: str
    app_password: str
    jwt_secret: str
    jwt_expire_hours: int = 72
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    timezone: str = "Asia/Kolkata"

    # LLM
    llm_provider: Literal["gemini", "groq"] = "gemini"
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    groq_api_key: str | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    llm_max_output_tokens: int = 32768  # Gemini 2.5 counts "thinking" here too; long listing pages need room

    # fetching
    fetch_concurrency: int = 10
    llm_concurrency: int = 3
    per_domain_delay_seconds: float = 1.0
    fetch_timeout_seconds: float = 20.0
    fetch_retries: int = 2
    playwright_enabled: bool = True
    max_content_chars: int = 40000

    # notifications
    resend_api_key: str | None = None
    email_from: str = "GovJob Alert <onboarding@resend.dev>"
    notify_email: str | None = None  # bootstrap value for the settings row
    dashboard_url: str | None = None  # used for the "+N more" link

    # Telegram (free official Bot API)
    telegram_bot_token: str | None = None

    # Stage 7: research + study plans
    tavily_api_key: str | None = None
    research_max_searches: int = 8        # Tavily calls per application (free tier: 1,000/month)
    verify_resource_links: bool = True    # check each resource URL answers before showing it as verified
    job_max_attempts: int = 3

    @field_validator("database_url")
    @classmethod
    def _force_async_driver(cls, v: str) -> str:
        return asyncpg_url(v)

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_config() -> AppConfig:
    return AppConfig()  # type: ignore[call-arg]
