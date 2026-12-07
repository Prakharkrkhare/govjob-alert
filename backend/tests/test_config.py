import pytest

from app.config import asyncpg_url


@pytest.mark.parametrize("raw,expected", [
    ("postgresql://u:p@ep-x-123.ap-southeast-1.aws.neon.tech/neondb?sslmode=require&channel_binding=require",
     "postgresql+asyncpg://u:p@ep-x-123.ap-southeast-1.aws.neon.tech/neondb?ssl=require"),
    ("postgres://u:p@dpg-abc.oregon-postgres.render.com/db", "postgresql+asyncpg://u:p@dpg-abc.oregon-postgres.render.com/db"),
    ("postgresql+asyncpg://govjob:govjob@db:5432/govjob", "postgresql+asyncpg://govjob:govjob@db:5432/govjob"),
    ("postgresql://u:p@h/db?sslmode=disable", "postgresql+asyncpg://u:p@h/db?ssl=disable"),
])
def test_asyncpg_url(raw, expected):
    assert asyncpg_url(raw) == expected
