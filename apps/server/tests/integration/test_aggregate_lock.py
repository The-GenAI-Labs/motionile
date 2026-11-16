import asyncio
from typing import Final

import pytest
from psycopg import AsyncConnection

from motionile.core.config import DatabaseSettings
from motionile.core.ids import new_id
from motionile.core.tasks.aggregate_lock import (
    Aggregate,
    AggregateLeaseLostError,
    lease_application_name,
    postgres_aggregate_lease,
)

WATCH_SECONDS: Final = 0.2
POLL_SECONDS: Final = 0.05
POLLS: Final = 200
FIND_LEASE_BACKEND: Final = "SELECT pid FROM pg_stat_activity WHERE application_name = %(name)s"
TERMINATE: Final = "SELECT pg_terminate_backend(%(pid)s)"


async def lease_backend(admin: AsyncConnection, name: str) -> int:
    for _ in range(POLLS):
        cursor = await admin.execute(FIND_LEASE_BACKEND, {"name": name})
        row = await cursor.fetchone()
        if row is not None:
            return int(row[0])
        await asyncio.sleep(POLL_SECONDS)
    pytest.fail("the lease connection never appeared in pg_stat_activity")


async def test_terminating_the_lease_backend_mid_run_aborts_the_run(migrated_database_url: str) -> None:
    hold = postgres_aggregate_lease(DatabaseSettings(url=migrated_database_url), watch_seconds=WATCH_SECONDS)
    job_id = new_id()
    reached_the_end: list[bool] = []

    async def run() -> None:
        async with hold(Aggregate.JOB, job_id) as held:
            assert held
            await asyncio.sleep(60)
            reached_the_end.append(True)

    task = asyncio.create_task(run())
    async with await AsyncConnection.connect(migrated_database_url, autocommit=True) as admin:
        pid = await lease_backend(admin, lease_application_name(Aggregate.JOB, job_id))
        await admin.execute(TERMINATE, {"pid": pid})

    with pytest.raises(AggregateLeaseLostError):
        await asyncio.wait_for(task, timeout=10)
    assert reached_the_end == []


async def test_a_second_lease_on_the_same_job_is_refused_while_the_first_is_held(migrated_database_url: str) -> None:
    hold = postgres_aggregate_lease(DatabaseSettings(url=migrated_database_url), watch_seconds=WATCH_SECONDS)
    job_id = new_id()

    async with hold(Aggregate.JOB, job_id) as first, hold(Aggregate.JOB, job_id) as second:
        assert (first, second) == (True, False)
    async with hold(Aggregate.JOB, job_id) as again:
        assert again
