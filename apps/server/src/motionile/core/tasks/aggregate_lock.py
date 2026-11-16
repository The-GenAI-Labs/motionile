from collections.abc import AsyncGenerator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from enum import StrEnum
from typing import Final, LiteralString
from uuid import UUID

from psycopg import AsyncConnection
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import DatabaseSettings

TRY_SESSION_LOCK: Final[LiteralString] = "SELECT pg_try_advisory_lock(hashtextextended(%(key)s, 0))"
TRY_TRANSACTION_LOCK: Final = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")


class Aggregate(StrEnum):
    JOB = "job"
    RENDER = "render"


type AggregateLease = Callable[[Aggregate, UUID], AbstractAsyncContextManager[bool]]


def aggregate_lock_key(aggregate: Aggregate, aggregate_id: UUID) -> str:
    return f"motionile.aggregate:{aggregate.value}:{aggregate_id}"


def postgres_aggregate_lease(database: DatabaseSettings) -> AggregateLease:
    @asynccontextmanager
    async def hold(aggregate: Aggregate, aggregate_id: UUID) -> AsyncGenerator[bool]:
        async with await AsyncConnection.connect(database.libpq_direct_url, autocommit=True) as connection:
            cursor = await connection.execute(TRY_SESSION_LOCK, {"key": aggregate_lock_key(aggregate, aggregate_id)})
            row = await cursor.fetchone()
            yield row is not None and bool(row[0])

    return hold


async def aggregate_is_idle(session: AsyncSession, aggregate: Aggregate, aggregate_id: UUID) -> bool:
    key = aggregate_lock_key(aggregate, aggregate_id)
    return bool(await session.scalar(TRY_TRANSACTION_LOCK, {"key": key}))
