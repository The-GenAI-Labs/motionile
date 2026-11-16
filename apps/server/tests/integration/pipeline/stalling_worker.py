import asyncio
import sys
from pathlib import Path
from typing import Final
from uuid import UUID

from psycopg import AsyncConnection

from motionile.core.config import get_settings
from motionile.core.tasks.aggregate_lock import Aggregate, AggregateLease, postgres_aggregate_lease
from motionile.core.tasks.app import create_task_app
from motionile.core.tasks.registry import Queue
from motionile.modules.generation import ResumeKind, install_runner

MOVE_TO_PLANNING: Final = (
    "UPDATE jobs SET status = 'planning', current_stage = 'plan', "
    "started_at = coalesce(started_at, now()), updated_at = now() "
    "WHERE id = %(job_id)s AND status = 'queued'"
)


class StallingRunner:
    def __init__(self, database_url: str, lease: AggregateLease, marker: Path) -> None:
        self._database_url = database_url
        self._lease = lease
        self._marker = marker

    async def run(self, job_id: UUID) -> None:
        async with self._lease(Aggregate.JOB, job_id) as held:
            if not held:
                return
            async with await AsyncConnection.connect(self._database_url, autocommit=True) as connection:
                await connection.execute(MOVE_TO_PLANNING, {"job_id": job_id})
            self._marker.write_text(str(job_id))
            await asyncio.Event().wait()

    async def resume(self, job_id: UUID, kind: ResumeKind, instructions: str | None) -> None:
        del kind, instructions
        await self.run(job_id)


async def main(marker: Path, heartbeat_interval_seconds: float) -> None:
    settings = get_settings()
    lease = postgres_aggregate_lease(settings.database)
    install_runner(StallingRunner(settings.database.libpq_direct_url, lease, marker))
    app = create_task_app(settings)
    async with app.open_async():
        await app.run_worker_async(
            queues=[Queue.GENERATION.value],
            update_heartbeat_interval=heartbeat_interval_seconds,
            install_signal_handlers=False,
            wait=True,
        )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), float(sys.argv[2])))
