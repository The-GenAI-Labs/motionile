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

    async def recover(self, arguments: Mapping[str, JSONValue], exhausted: bool) -> Resumption:
        job_id = job_id_of(arguments)
        if job_id is None:
            return Resumption.ABANDON
        async with self._open_sweeper() as sweeper:
            outcome = await sweeper.recover_stalled(job_id, exhausted=exhausted)
        logger.info("generation.stalled_job_recovered", job_id=str(job_id), exhausted=exhausted, outcome=outcome.value)
        return outcome

    def task(self, name: str, max_attempts: int) -> ResumableTask:
        return ResumableTask(name=name, queue=Queue.GENERATION, max_attempts=max_attempts, recover=self.recover)
