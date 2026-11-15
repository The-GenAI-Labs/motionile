from collections.abc import AsyncGenerator, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Final
from uuid import UUID

import structlog
from procrastinate.types import JSONValue

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.registry import Queue
from motionile.core.tasks.stalled import ResumableTask, Resumption
from motionile.modules.generation.sweepers import Sweeper

APPLICATION_NAME: Final = "motionile-generation-recovery"

type SweeperSource = Callable[[], AbstractAsyncContextManager[Sweeper]]

logger = structlog.get_logger(__name__)


@asynccontextmanager
async def worker_sweeper() -> AsyncGenerator[Sweeper]:
    from motionile.modules.generation.sweeper_wiring import sweeper_for  # noqa: PLC0415

    resources = build_resources(get_settings(), application_name=APPLICATION_NAME)
    try:
        yield sweeper_for(resources)
    finally:
        await resources.aclose()


def job_id_of(arguments: Mapping[str, JSONValue]) -> UUID | None:
    value = arguments.get("job_id")
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


class StalledGenerationJobs:
    def __init__(self, open_sweeper: SweeperSource = worker_sweeper) -> None:
        self._open_sweeper = open_sweeper

    async def claim(self, arguments: Mapping[str, JSONValue]) -> Resumption:
        job_id = job_id_of(arguments)
        if job_id is None:
            return Resumption.ABANDON
        async with self._open_sweeper() as sweeper:
            renewed = await sweeper.renew_lease(job_id)
        logger.info("generation.stalled_job_claimed", job_id=str(job_id), resumed=renewed)
        return Resumption.RESUME if renewed else Resumption.ABANDON

    async def give_up(self, arguments: Mapping[str, JSONValue]) -> None:
        job_id = job_id_of(arguments)
        if job_id is None:
            return
        async with self._open_sweeper() as sweeper:
            failed = await sweeper.fail_unrecoverable(job_id)
        logger.warning("generation.stalled_job_failed", job_id=str(job_id), failed=failed)

    def task(self, name: str, max_attempts: int) -> ResumableTask:
        return ResumableTask(
            name=name, queue=Queue.GENERATION, max_attempts=max_attempts, claim=self.claim, give_up=self.give_up
        )
