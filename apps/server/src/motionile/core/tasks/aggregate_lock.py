import asyncio
from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager, suppress
from enum import StrEnum
from typing import Final, LiteralString, Protocol
from uuid import UUID

import psycopg
import structlog
from psycopg import AsyncConnection
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import DatabaseSettings

TRY_SESSION_LOCK: Final[LiteralString] = "SELECT pg_try_advisory_lock(hashtextextended(%(key)s, 0))"
LEASE_HELD: Final[LiteralString] = (
    "SELECT count(*) FROM pg_locks WHERE locktype = 'advisory' AND pid = pg_backend_pid() AND granted"
)
TRY_TRANSACTION_LOCK: Final = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")
WATCH_SECONDS: Final = 30.0
LEASE_CONNECT_TIMEOUT_SECONDS: Final = 10
LEASE_KEEPALIVE_IDLE_SECONDS: Final = 30
LEASE_KEEPALIVE_INTERVAL_SECONDS: Final = 10
LEASE_KEEPALIVE_PROBES: Final = 3

logger = structlog.get_logger(__name__)


class Aggregate(StrEnum):
    JOB = "job"
    RENDER = "render"
    STUDIO_ASSET = "studio_asset"
    STUDIO_EXPORT = "studio_export"


type AggregateLease = Callable[[Aggregate, UUID], AbstractAsyncContextManager[bool]]


class LeaseCursor(Protocol):
    async def fetchone(self) -> tuple[object, ...] | None: ...


class LeaseConnection(Protocol):
    async def execute(self, query: LiteralString, params: Mapping[str, object] | None = None) -> LeaseCursor: ...


type LeaseConnect = Callable[[str, str], AbstractAsyncContextManager[LeaseConnection]]


class AggregateBusyError(RuntimeError):
    def __init__(self, aggregate: Aggregate, aggregate_id: UUID) -> None:
        super().__init__(f"another task holds the lease of {aggregate.value} {aggregate_id}; retry later")
        self.aggregate = aggregate
        self.aggregate_id = aggregate_id


class AggregateLeaseLostError(RuntimeError):
    def __init__(self, aggregate: Aggregate, aggregate_id: UUID) -> None:
        super().__init__(f"the lease connection of {aggregate.value} {aggregate_id} was lost; the run stopped")
        self.aggregate = aggregate
        self.aggregate_id = aggregate_id


def aggregate_lock_key(aggregate: Aggregate, aggregate_id: UUID) -> str:
    return f"motionile.aggregate:{aggregate.value}:{aggregate_id}"


def lease_application_name(aggregate: Aggregate, aggregate_id: UUID) -> str:
    return f"motionile-lease-{aggregate.value}-{aggregate_id}"


@asynccontextmanager
async def psycopg_lease_connection(url: str, application_name: str) -> AsyncGenerator[LeaseConnection]:
    async with await AsyncConnection.connect(
        url,
        autocommit=True,
        application_name=application_name,
        connect_timeout=LEASE_CONNECT_TIMEOUT_SECONDS,
        keepalives=1,
        keepalives_idle=LEASE_KEEPALIVE_IDLE_SECONDS,
        keepalives_interval=LEASE_KEEPALIVE_INTERVAL_SECONDS,
        keepalives_count=LEASE_KEEPALIVE_PROBES,
    ) as connection:
        yield connection


async def lease_is_held(connection: LeaseConnection) -> bool:
    try:
        cursor = await connection.execute(LEASE_HELD)
        row = await cursor.fetchone()
    except (psycopg.Error, OSError, TimeoutError):
        return False
    return row is not None and int(str(row[0])) > 0


async def watch_lease(
    connection: LeaseConnection,
    owner: asyncio.Task[object] | None,
    lost: asyncio.Event,
    watch_seconds: float,
    name: str,
) -> None:
    while True:
        await asyncio.sleep(watch_seconds)
        try:
            async with asyncio.timeout(watch_seconds):
                held = await lease_is_held(connection)
        except TimeoutError:
            held = False
        if held:
            continue
        lost.set()
        logger.warning("tasks.aggregate_lease_lost", lease=name)
        if owner is not None:
            owner.cancel()
        return


@asynccontextmanager
async def watched(
    connection: LeaseConnection, aggregate: Aggregate, aggregate_id: UUID, watch_seconds: float
) -> AsyncGenerator[None]:
    owner = asyncio.current_task()
    lost = asyncio.Event()
    name = lease_application_name(aggregate, aggregate_id)
    watchdog = asyncio.create_task(watch_lease(connection, owner, lost, watch_seconds, name))
    try:
        yield
    except asyncio.CancelledError:
        if not lost.is_set():
            raise
        if owner is not None:
            owner.uncancel()
        raise AggregateLeaseLostError(aggregate, aggregate_id) from None
    finally:
        watchdog.cancel()
        with suppress(asyncio.CancelledError):
            await watchdog


def postgres_aggregate_lease(
    database: DatabaseSettings,
    *,
    watch_seconds: float = WATCH_SECONDS,
    connect: LeaseConnect = psycopg_lease_connection,
) -> AggregateLease:
    @asynccontextmanager
    async def hold(aggregate: Aggregate, aggregate_id: UUID) -> AsyncGenerator[bool]:
        name = lease_application_name(aggregate, aggregate_id)
        async with connect(database.libpq_direct_url, name) as connection:
            cursor = await connection.execute(TRY_SESSION_LOCK, {"key": aggregate_lock_key(aggregate, aggregate_id)})
            row = await cursor.fetchone()
            if row is None or not row[0]:
                yield False
                return
            async with watched(connection, aggregate, aggregate_id, watch_seconds):
                yield True

    return hold


async def aggregate_is_idle(session: AsyncSession, aggregate: Aggregate, aggregate_id: UUID) -> bool:
    key = aggregate_lock_key(aggregate, aggregate_id)
    return bool(await session.scalar(TRY_TRANSACTION_LOCK, {"key": key}))
