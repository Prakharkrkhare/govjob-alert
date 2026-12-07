from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_config
from app.models import AppSettings


async def get_or_create_settings(session: AsyncSession) -> AppSettings:
    st = await session.get(AppSettings, 1)
    if st is None:
        st = AppSettings(id=1, notify_email=(get_config().notify_email or None))
        session.add(st)
        try:
            await session.commit()
        except IntegrityError:  # another process created it first
            await session.rollback()
            st = await session.get(AppSettings, 1)
        else:
            await session.refresh(st)
    return st  # type: ignore[return-value]
