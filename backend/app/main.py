from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import get_config
from app.db import engine
from app.routers import applications, auth, notices, notifications, settings, sources, stats

cfg = get_config()
app = FastAPI(title="GovJob Alert", version="1.0.0",
              description=f"Dashboard: {cfg.dashboard_url}" if cfg.dashboard_url else None)
app.add_middleware(CORSMiddleware, allow_origins=cfg.cors_list, allow_methods=["*"], allow_headers=["*"])

api = APIRouter(prefix="/api")
api.include_router(auth.router)
api.include_router(sources.router)
api.include_router(settings.router)
api.include_router(notifications.router)
api.include_router(notices.router)
api.include_router(stats.router)
api.include_router(applications.router)
app.include_router(api)


@app.get("/healthz", include_in_schema=False)
async def healthz() -> dict:
    """Liveness only (no DB): used by Render's health checks so they never keep a free database awake."""
    return {"status": "ok"}


@app.get("/health")
async def health() -> dict:
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
    return {"status": "ok"}
