from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.models import Delivery


class Ledger:
    """Remembers which (digest key, channel) pairs were delivered."""

    def __init__(self, session_factory: async_sessionmaker):
        self._sf = session_factory

    async def done(self, key: str, channel: str) -> bool:
        async with self._sf() as s:
            return (await s.scalar(select(Delivery.id).where(Delivery.key == key, Delivery.channel == channel))) is not None

    async def mark(self, key: str, channel: str) -> None:
        async with self._sf() as s:
            await s.execute(pg_insert(Delivery).values(key=key, channel=channel)
                            .on_conflict_do_nothing(constraint="uq_deliveries_key_channel"))
            await s.commit()
