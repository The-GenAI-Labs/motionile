from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Final, Protocol, cast

import structlog
from procrastinate.types import JSONValue
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.app import TASK_NAMESPACE
from motionile.core.tasks.registry import Queue, periodic_task

RECOVER_STALLED_JOBS_TASK: Final = "tasks.recover_stalled_jobs"
RECOVERY_LOCK_KEY: Final = "motionile.tasks.recover_stalled_jobs"
APPLICATION_NAME: Final = "motionile-stalled-recovery"

SINGLE_FLIGHT = text("SELECT pg_try_advisory_xact_lock(hashtextextended(:key, 0))")
STALLED_JOBS = text(
    """
    SELECT job.id, job.task_name, job.attempts, job.args, job.worker_id
    FROM procrastinate_jobs AS job
    LEFT JOIN procrastinate_workers AS worker ON worker.id = job.worker_id
    WHERE job.status = 'doing'
      AND job.queue_name = CAST(:queue AS varchar)
      AND (
        (job.worker_id IS NOT NULL
         AND worker.last_heartbeat < now() - make_interval(secs => CAST(:seconds AS double precision)))
        OR (job.worker_id IS NULL
            AND NOT EXISTS (
              SELECT 1 FROM procrastinate_events AS event
              WHERE event.job_id = job.id
                AND event.type = 'started'
                AND event.at >= now() - make_interval(secs => CAST(:seconds AS double precision))
            ))
      )
    ORDER BY job.id
    """
)
RETRY_JOB = text(
    """
    UPDATE procrastinate_jobs
    SET status = 'todo', attempts = attempts + 1, scheduled_at = now()
    WHERE id = :id
      AND status = 'doing'
      AND NOT abort_requested
      AND worker_id IS NOT DISTINCT FROM CAST(:worker_id AS bigint)
    RETURNING id
    """
)
FAIL_JOB = text(
    """
    UPDATE procrastinate_jobs
    SET status = 'failed', abort_requested = false, attempts = attempts + 1
    WHERE id = :id
      AND status = 'doing'
      AND worker_id IS NOT DISTINCT FROM CAST(:worker_id AS bigint)
    RETURNING id
    """
)

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]

logger = structlog.get_logger(__name__)


class Resumption(StrEnum):
    RESUME = "resume"
    ABANDON = "abandon"
    SKIP = "skip"


@dataclass(frozen=True, slots=True)
class StalledJob:
    id: int
    task_name: str
    attempts: int
    arguments: Mapping[str, JSONValue]
    worker_id: int | None


type Recover = Callable[[Mapping[str, JSONValue], bool], Awaitable[Resumption]]


@dataclass(frozen=True, slots=True)
class ResumableTask:
    name: str
    queue: Queue
    max_attempts: int
    recover: Recover

    def exhausted(self, job: StalledJob) -> bool:
        return job.attempts + 1 >= self.max_attempts


class DuplicateResumableTaskError(ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"resumable task {name!r} is already registered")


@dataclass
class ResumableTasks:
    _tasks: dict[str, ResumableTask] = field(default_factory=dict[str, ResumableTask])

    def register(self, task: ResumableTask) -> None:
        if task.name in self._tasks:
            raise DuplicateResumableTaskError(task.name)
        self._tasks[task.name] = task

    def get(self, name: str) -> ResumableTask | None:
        return self._tasks.get(name)

    def queues(self) -> list[Queue]:
        return sorted({task.queue for task in self._tasks.values()})

    def clear(self) -> None:
        self._tasks.clear()


resumable_tasks = ResumableTasks()


class StalledJobQueue(Protocol):
    def single_flight(self) -> AbstractAsyncContextManager[bool]: ...

    async def stalled(self, queue: Queue, seconds: float) -> Sequence[StalledJob]: ...

    async def retry(self, job: StalledJob) -> bool: ...

    async def fail(self, job: StalledJob) -> bool: ...


def arguments_of(value: object) -> Mapping[str, JSONValue]:
    if isinstance(value, Mapping):
        entries = cast("Mapping[object, JSONValue]", value)
        return {str(key): item for key, item in entries.items()}
    return {}


class PostgresStalledJobs:
    def __init__(self, transaction: Transaction, namespace: str = TASK_NAMESPACE) -> None:
        self._transaction = transaction
        self._prefix = f"{namespace}:"

    @asynccontextmanager
    async def single_flight(self) -> AsyncGenerator[bool]:
        async with self._transaction() as session:
            yield bool(await session.scalar(SINGLE_FLIGHT, {"key": RECOVERY_LOCK_KEY}))

    async def stalled(self, queue: Queue, seconds: float) -> Sequence[StalledJob]:
        async with self._transaction() as session:
            rows = (await session.execute(STALLED_JOBS, {"queue": queue.value, "seconds": seconds})).all()
        return [
            StalledJob(
                id=int(row.id),
                task_name=str(row.task_name).removeprefix(self._prefix),
                attempts=int(row.attempts),
                arguments=arguments_of(row.args),
                worker_id=None if row.worker_id is None else int(row.worker_id),
            )
            for row in rows
        ]

    async def retry(self, job: StalledJob) -> bool:
        return await self._update(RETRY_JOB, job)

    async def fail(self, job: StalledJob) -> bool:
        return await self._update(FAIL_JOB, job)

    async def _update(self, statement: Any, job: StalledJob) -> bool:
        async with self._transaction() as session:
            changed = await session.scalar(statement, {"id": job.id, "worker_id": job.worker_id})
        return changed is not None


@dataclass
class RecoveryReport:
    resumed: int = 0
    exhausted: int = 0
    abandoned: int = 0
    skipped: int = 0
    unmanaged: int = 0
    raced: int = 0
    overlapping: bool = False

    @property
    def handled(self) -> int:
        return self.resumed + self.exhausted + self.abandoned + self.skipped + self.unmanaged + self.raced


class StalledJobRecovery:
    def __init__(self, queue: StalledJobQueue, tasks: ResumableTasks, thresholds: Mapping[Queue, float]) -> None:
        self._queue = queue
        self._tasks = tasks
        self._thresholds = thresholds

    async def run(self) -> RecoveryReport:
        report = RecoveryReport()
        async with self._queue.single_flight() as acquired:
            if not acquired:
                report.overlapping = True
                logger.info("tasks.stalled_recovery_overlapping")
                return report
            for queue in self._tasks.queues():
                seconds = self._thresholds.get(queue)
                if seconds is None:
                    logger.warning("tasks.stalled_recovery_without_threshold", queue=queue.value)
                    continue
                for job in await self._queue.stalled(queue, seconds):
                    await self._recover(job, report)
        if report.handled:
            logger.warning(
                "tasks.stalled_jobs_recovered",
                resumed=report.resumed,
                exhausted=report.exhausted,
                abandoned=report.abandoned,
                skipped=report.skipped,
                unmanaged=report.unmanaged,
                raced=report.raced,
            )
        return report

    async def _recover(self, job: StalledJob, report: RecoveryReport) -> None:
        task = self._tasks.get(job.task_name)
        if task is None:
            report.unmanaged += 1
            return
        bound = logger.bind(task=job.task_name, task_job_id=job.id, attempts=job.attempts)
        exhausted = task.exhausted(job)
        try:
            outcome = await task.recover(job.arguments, exhausted)
            if outcome is Resumption.SKIP:
                report.skipped += 1
                bound.info("tasks.stalled_job_still_running")
                return
            if outcome is Resumption.RESUME and not exhausted:
                if await self._queue.retry(job):
                    report.resumed += 1
                    bound.info("tasks.stalled_job_resumed")
                else:
                    report.raced += 1
                return
            if not await self._queue.fail(job):
                report.raced += 1
                return
            if exhausted:
                report.exhausted += 1
                bound.warning("tasks.stalled_job_exhausted")
            else:
                report.abandoned += 1
                bound.info("tasks.stalled_job_abandoned")
        except Exception:
            bound.exception("tasks.stalled_job_recovery_failed")


def thresholds_for() -> dict[Queue, float]:
    settings = get_settings().tasks
    return {
        Queue.GENERATION: float(settings.stalled_generation_seconds),
        Queue.RENDER: float(settings.stalled_render_seconds),
    }


@periodic_task(name=RECOVER_STALLED_JOBS_TASK, queue=Queue.DEFAULT, cron="* * * * *")
async def recover_stalled_jobs() -> None:
    resources = build_resources(get_settings(), application_name=APPLICATION_NAME)
    try:
        recovery = StalledJobRecovery(
            PostgresStalledJobs(resources.database.transaction), resumable_tasks, thresholds_for()
        )
        await recovery.run()
    finally:
        await resources.aclose()
