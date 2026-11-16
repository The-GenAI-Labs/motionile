import asyncio
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import LiteralString
from uuid import UUID

import psycopg
import pytest

from motionile.core.config import DatabaseSettings
from motionile.core.tasks.aggregate_lock import (
    LEASE_CONNECTION_OPTIONS,
    LEASE_HELD,
    TRY_SESSION_LOCK,
    Aggregate,
    AggregateLeaseLostError,
    LeaseConnection,
    lease_application_name,
    postgres_aggregate_lease,
)

JOB_ID = UUID(int=7)
WATCH_SECONDS = 0.01


@dataclass
class FakeCursor:
    row: tuple[object, ...] | None

    async def fetchone(self) -> tuple[object, ...] | None:
        return self.row


@dataclass
class FakeLeaseConnection:
    granted: bool = True
    healthy_checks: int = 1_000_000
    checks: int = 0
    queries: list[str] = field(default_factory=list[str])

    async def execute(self, query: LiteralString, params: Mapping[str, object] | None = None) -> FakeCursor:
        del params
        self.queries.append(query)
        if query == TRY_SESSION_LOCK:
            return FakeCursor((self.granted,))
        assert query == LEASE_HELD
        self.checks += 1
        if self.checks > self.healthy_checks:
            raise psycopg.OperationalError("terminating connection due to administrator command")
        return FakeCursor((1,))


@dataclass
class Connector:
    connection: FakeLeaseConnection
    opened: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])

    @asynccontextmanager
    async def __call__(self, url: str, application_name: str) -> AsyncGenerator[LeaseConnection]:
        self.opened.append((url, application_name))
        yield self.connection


async def test_a_held_lease_is_watched_while_the_run_works_and_names_its_connection() -> None:
    connection = FakeLeaseConnection()
    connector = Connector(connection)
    hold = postgres_aggregate_lease(
        DatabaseSettings(url="postgresql://app@db/motionile"), watch_seconds=WATCH_SECONDS, connect=connector
    )

    async with hold(Aggregate.JOB, JOB_ID) as held:
        assert held
        await asyncio.sleep(WATCH_SECONDS * 20)

    assert connection.checks >= 3
    assert connector.opened == [("postgresql://app@db/motionile", lease_application_name(Aggregate.JOB, JOB_ID))]


async def test_a_lease_that_is_taken_is_reported_without_a_watchdog() -> None:
    connection = FakeLeaseConnection(granted=False)
    hold = postgres_aggregate_lease(
        DatabaseSettings(url="postgresql://app@db/motionile"),
        watch_seconds=WATCH_SECONDS,
        connect=Connector(connection),
    )

    async with hold(Aggregate.RENDER, JOB_ID) as held:
        assert not held
        await asyncio.sleep(WATCH_SECONDS * 5)

    assert connection.checks == 0


async def test_losing_the_lease_connection_stops_the_run_with_an_error_the_queue_retries() -> None:
    connection = FakeLeaseConnection(healthy_checks=2)
    hold = postgres_aggregate_lease(
        DatabaseSettings(url="postgresql://app@db/motionile"),
        watch_seconds=WATCH_SECONDS,
        connect=Connector(connection),
    )
    finished: list[bool] = []

    async def run() -> None:
        async with hold(Aggregate.JOB, JOB_ID):
            await asyncio.sleep(5)
            finished.append(True)

    with pytest.raises(AggregateLeaseLostError):
        await run()

    assert finished == []
    task = asyncio.current_task()
    assert task is not None
    assert task.cancelling() == 0


async def test_an_outside_cancellation_is_not_mistaken_for_a_lost_lease() -> None:
    connection = FakeLeaseConnection()
    hold = postgres_aggregate_lease(
        DatabaseSettings(url="postgresql://app@db/motionile"),
        watch_seconds=WATCH_SECONDS,
        connect=Connector(connection),
    )

    async def run() -> None:
        async with hold(Aggregate.JOB, JOB_ID):
            await asyncio.sleep(5)

    task = asyncio.create_task(run())
    await asyncio.sleep(WATCH_SECONDS * 3)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


def test_the_lease_connection_detects_a_dead_peer_and_fails_fast() -> None:
    assert LEASE_CONNECTION_OPTIONS["keepalives"] == 1
    assert LEASE_CONNECTION_OPTIONS["keepalives_idle"] <= 30
    assert LEASE_CONNECTION_OPTIONS["connect_timeout"] <= 10
    assert len(lease_application_name(Aggregate.RENDER, UUID(int=2**128 - 1))) <= 63
