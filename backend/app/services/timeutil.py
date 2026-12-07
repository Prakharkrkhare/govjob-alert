from datetime import date, datetime
from zoneinfo import ZoneInfo

from app.config import get_config


def today_local() -> date:
    """Today's date in the configured timezone (Asia/Kolkata by default)."""
    return datetime.now(ZoneInfo(get_config().timezone)).date()
