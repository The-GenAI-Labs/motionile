from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol

import structlog
from procrastinate.jobs import Job, Status
from procrastinate.types import JSONValue

from motionile.core.config import get_settings
from motionile.core.tasks.app import TASK_NAMESPACE, registered_task_app
from motionile.core.tasks.registry import Queue, periodic_task

RECOVER_STALLED_JOBS_TASK = "tasks.recover_stalled_jobs"

logger = structlog.get_logger(__name__)


class Resumption(StrEnum):
    RESUME = "resume"
    ABANDON = "abandon"


@dataclass(frozen=True, slots=True)
class StalledJob:
    id: int
    task_name: str
    attempts: int
    arguments: Mapping[str, JSONValue]


type ClaimLease = Callable[[Mapping[str, JSONValue]], Awaitable[Resumption]]
type GiveUp = Callable[[Mapping[str, JSONValue]], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class ResumableTask:
    name: str
    queue: Queue
    max_attempts: int
    claim: ClaimLease
    give_up: GiveUp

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
    async def stalled(self, queue: Queue, heartbeat_seconds: float) -> Sequence[StalledJob]: ...

    async def retry(self, job: StalledJob) -> None: ...

    async def fail(self, job: StalledJob) -> None: ...


class StalledJobManager(Protocol):
    async def get_stalled_jobs(
        self,
        nb_seconds: int | None = None,
        queue: str | None = None,
        task_name: str | None = None,
        seconds_since_heartbeat: float = 30,
    ) -> Iterable[Job]: ...

    async def retry_job(
        self,
        job: Job,
        retry_at: datetime | None = None,
        priority: int | None = None,
        queue: str | None = None,
        lock: str | None = None,
    ) -> None: ...

    async def finish_job(self, job: Job, status: Status, delete_job: bool) -> None: ...


class ProcrastinateStalledJobs:
    def __init__(self, manager: StalledJobManager, namespace: str) -> None:
        self._manager = manager
        self._prefix = f"{namespace}:"
        self._jobs: dict[int, Job] = {}

    async def stalled(self, queue: Queue, heartbeat_seconds: float) -> Sequence[StalledJob]:
        found = await self._manager.get_stalled_jobs(queue=queue.value, seconds_since_heartbeat=heartbeat_seconds)
        stalled: list[StalledJob] = []
        for job in found:
            if job.id is None:
                continue
            self._jobs[job.id] = job
            stalled.append(
                StalledJob(
                    id=job.id,
                    task_name=job.task_name.removeprefix(self._prefix),
                    attempts=job.attempts,
                    arguments=job.task_kwargs,
                )
            )
        return stalled

    async def retry(self, job: StalledJob) -> None:
        await self._manager.retry_job(self._jobs.pop(job.id))

    async def fail(self, job: StalledJob) -> None:
        await self._manager.finish_job(self._jobs.pop(job.id), status=Status.FAILED, delete_job=False)


@dataclass
class RecoveryReport:
    resumed: int = 0
    exhausted: int = 0
    abandoned: int = 0
    unmanaged: int = 0

    @property
    def handled(self) -> int:
        return self.resumed + self.exhausted + self.abandoned + self.unmanaged


class StalledJobRecovery:
    def __init__(self, queue: StalledJobQueue, tasks: ResumableTasks, heartbeat_seconds: float) -> None:
        self._queue = queue
        self._tasks = tasks
        self._heartbeat_seconds = heartbeat_seconds

    async def run(self) -> RecoveryReport:
        report = RecoveryReport()
        for queue in self._tasks.queues():
            for job in await self._queue.stalled(queue, self._heartbeat_seconds):
                await self._recover(job, report)
        if report.handled:
            logger.warning(
                "tasks.stalled_jobs_recovered",
                resumed=report.resumed,
                exhausted=report.exhausted,
                abandoned=report.abandoned,
                unmanaged=report.unmanaged,
            )
        return report

    async def _recover(self, job: StalledJob, tally: RecoveryReport) -> None:
        task = self._tasks.get(job.task_name)
        if task is None:
            tally.unmanaged += 1
            return
        bound = logger.bind(task=job.task_name, task_job_id=job.id, attempts=job.attempts)
        try:
            if task.exhausted(job):
                await task.give_up(job.arguments)
                await self._queue.fail(job)
                tally.exhausted += 1
                bound.warning("tasks.stalled_job_exhausted")
                return
            if await task.claim(job.arguments) is Resumption.RESUME:
                await self._queue.retry(job)
                tally.resumed += 1
                bound.info("tasks.stalled_job_resumed")
                return
            await self._queue.fail(job)
            tally.abandoned += 1
            bound.info("tasks.stalled_job_abandoned")
        except Exception:
            bound.exception("tasks.stalled_job_recovery_failed")


@periodic_task(name=RECOVER_STALLED_JOBS_TASK, queue=Queue.DEFAULT, cron="* * * * *")
async def recover_stalled_jobs() -> None:
    recovery = StalledJobRecovery(
        ProcrastinateStalledJobs(registered_task_app().job_manager, TASK_NAMESPACE),
        resumable_tasks,
        get_settings().tasks.stalled_heartbeat_seconds,
    )
    await recovery.run()
