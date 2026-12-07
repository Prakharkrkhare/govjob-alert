import os

# Settings the app needs just to import; real values come from .env / the environment in production.
os.environ.setdefault("DATABASE_URL", "postgresql+asyncpg://govjob:govjob@localhost:5432/govjob")
os.environ.setdefault("APP_PASSWORD", "test")
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("DASHBOARD_URL", "https://dash.example.com")
os.environ.setdefault("TIMEZONE", "Asia/Kolkata")
