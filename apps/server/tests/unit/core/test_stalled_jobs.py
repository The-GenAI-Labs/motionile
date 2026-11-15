from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

import pytest
from procrastinate.jobs import Job, Status
from procrastinate.types import JSONValue

from motionile.core.tasks.registry import TASK_MODULES, Queue
from motionile.core.tasks.stalled import (
    DuplicateResumableTaskError,
    ProcrastinateStalledJobs,
    RecoveryReport,
    ResumableTask,
    ResumableTasks,
    Resumption,
    StalledJob,
    StalledJobRecovery,
)


@dataclass
class FakeQueue:
    jobs: dict[Queue, list[StalledJob]] = field(default_factory=dict[Queue, list[StalledJob]])
    retried: list[int] = field(default_factory=list[int])
    failed: list[int] = field(default_factory=list[int])
    asked: list[tuple[Queue, float]] = field(default_factory=list[tuple[Queue, float]])

    async def stalled(self, queue: Queue, heartbeat_seconds: float) -> Sequence[StalledJob]:
        self.asked.append((queue, heartbeat_seconds))
        return self.jobs.get(queue, [])

    async def retry(self, job: StalledJob) -> None:
        self.retried.append(job.id)

    async def fail(self, job: StalledJob) -> None:
        self.failed.append(job.id)


@dataclass
class FakeAggregate:
    resumable: set[str] = field(default_factory=set[str])
    claimed: list[str] = field(default_factory=list[str])
    given_up: list[str] = field(default_factory=list[str])
    broken: set[str] = field(default_factory=set[str])

    async def claim(self, arguments: Mapping[str, JSONValue]) -> Resumption:
        key = str(arguments["id"])
        if key in self.broken:
            raise RuntimeError("database down")
        self.claimed.append(key)
        return Resumption.RESUME if key in self.resumable else Resumption.ABANDON

    async def give_up(self, arguments: Mapping[str, JSONValue]) -> None:
        self.given_up.append(str(arguments["id"]))


def job(job_id: int, key: str, *, attempts: int = 0, task: str = "generation.run_job") -> StalledJob:
    return StalledJob(id=job_id, task_name=task, attempts=attempts, arguments={"id": key})


def registry(aggregate: FakeAggregate, *, max_attempts: int = 3) -> ResumableTasks:
    tasks = ResumableTasks()
    tasks.register(
        ResumableTask(
            name="generation.run_job",
            queue=Queue.GENERATION,
            max_attempts=max_attempts,
            claim=aggregate.claim,
            give_up=aggregate.give_up,
        )
    )
    return tasks


async def test_a_stalled_job_whose_aggregate_is_still_running_is_put_back_in_the_queue() -> None:
    aggregate = FakeAggregate(resumable={"a"})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a")]})

    report = await StalledJobRecovery(queue, registry(aggregate), 120).run()

    assert report == RecoveryReport(resumed=1)
    assert (queue.retried, queue.failed, aggregate.claimed, aggregate.given_up) == ([1], [], ["a"], [])
    assert queue.asked == [(Queue.GENERATION, 120)]


async def test_a_stalled_job_whose_aggregate_already_ended_is_closed_without_a_retry() -> None:
    aggregate = FakeAggregate()
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "done")]})

    report = await StalledJobRecovery(queue, registry(aggregate), 120).run()

    assert report == RecoveryReport(abandoned=1)
    assert (queue.retried, queue.failed) == ([], [1])


async def test_the_last_allowed_attempt_gives_up_and_fails_the_aggregate_instead_of_retrying() -> None:
    aggregate = FakeAggregate(resumable={"a", "b"})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a", attempts=1), job(2, "b", attempts=2)]})

    report = await StalledJobRecovery(queue, registry(aggregate, max_attempts=3), 120).run()

    assert report == RecoveryReport(resumed=1, exhausted=1)
    assert queue.retried == [1]
    assert queue.failed == [2]
    assert aggregate.given_up == ["b"]
    assert aggregate.claimed == ["a"]


async def test_jobs_of_tasks_without_a_resumption_policy_are_left_alone() -> None:
    aggregate = FakeAggregate(resumable={"a"})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a", task="media.check_composition")]})

    report = await StalledJobRecovery(queue, registry(aggregate), 120).run()

    assert report == RecoveryReport(unmanaged=1)
    assert (queue.retried, queue.failed, aggregate.claimed) == ([], [], [])


async def test_one_job_that_cannot_be_recovered_does_not_stop_the_others() -> None:
    aggregate = FakeAggregate(resumable={"b"}, broken={"a"})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a"), job(2, "b")]})

    report = await StalledJobRecovery(queue, registry(aggregate), 120).run()

    assert report == RecoveryReport(resumed=1)
    assert (queue.retried, queue.failed) == ([2], [])


async def test_only_the_queues_of_registered_tasks_are_inspected() -> None:
    aggregate = FakeAggregate()
    tasks = registry(aggregate)
    tasks.register(
        ResumableTask(
            name="render.run", queue=Queue.RENDER, max_attempts=3, claim=aggregate.claim, give_up=aggregate.give_up
        )
    )
    queue = FakeQueue()

    assert await StalledJobRecovery(queue, tasks, 60).run() == RecoveryReport()
    assert queue.asked == [(Queue.GENERATION, 60), (Queue.RENDER, 60)]


def test_a_task_name_is_registered_once() -> None:
    aggregate = FakeAggregate()
    tasks = registry(aggregate)

    with pytest.raises(DuplicateResumableTaskError):
        tasks.register(
            ResumableTask(
                name="generation.run_job",
                queue=Queue.GENERATION,
                max_attempts=3,
                claim=aggregate.claim,
                give_up=aggregate.give_up,
            )
        )


def test_the_recovery_task_is_loaded_by_the_workers() -> None:
    assert "motionile.core.tasks.stalled" in TASK_MODULES


def test_the_generation_and_render_tasks_share_their_retry_budget_with_recovery() -> None:
    from motionile.core.tasks.stalled import resumable_tasks  # noqa: PLC0415
    from motionile.modules.generation.tasks import GENERATION_RETRY, RESUME_JOB_TASK, RUN_JOB_TASK  # noqa: PLC0415
    from motionile.modules.media.tasks import RENDER_RETRY, RENDER_RUN_TASK  # noqa: PLC0415

    run, resume, render = (resumable_tasks.get(name) for name in (RUN_JOB_TASK, RESUME_JOB_TASK, RENDER_RUN_TASK))

    assert run is not None
    assert resume is not None
    assert render is not None
    assert (run.queue, run.max_attempts) == (Queue.GENERATION, GENERATION_RETRY.max_attempts)
    assert (resume.queue, resume.max_attempts) == (Queue.GENERATION, GENERATION_RETRY.max_attempts)
    assert (render.queue, render.max_attempts) == (Queue.RENDER, RENDER_RETRY.max_attempts)


@dataclass
class FakeJobManager:
    found: list[Job] = field(default_factory=list[Job])
    asked: list[tuple[str | None, float]] = field(default_factory=list[tuple[str | None, float]])
    retried: list[int | None] = field(default_factory=list[int | None])
    finished: list[tuple[int | None, Status, bool]] = field(default_factory=list[tuple[int | None, Status, bool]])

    async def get_stalled_jobs(
        self,
        nb_seconds: int | None = None,
        queue: str | None = None,
        task_name: str | None = None,
        seconds_since_heartbeat: float = 30,
    ) -> Iterable[Job]:
        assert (nb_seconds, task_name) == (None, None)
        self.asked.append((queue, seconds_since_heartbeat))
        return self.found

    async def retry_job(
        self,
        job: Job,
        retry_at: datetime | None = None,
        priority: int | None = None,
        queue: str | None = None,
        lock: str | None = None,
    ) -> None:
        assert (retry_at, priority, queue, lock) == (None, None, None, None)
        self.retried.append(job.id)

    async def finish_job(self, job: Job, status: Status, delete_job: bool) -> None:
        self.finished.append((job.id, status, delete_job))


def procrastinate_job(job_id: int, *, attempts: int) -> Job:
    return Job(
        id=job_id,
        queue="generation",
        lock=f"lock-{job_id}",
        queueing_lock=None,
        task_name="motionile:generation.run_job",
        task_kwargs={"job_id": f"job-{job_id}"},
        attempts=attempts,
    )


async def test_procrastinate_jobs_are_found_by_stale_worker_heartbeat_and_named_without_the_namespace() -> None:
    manager = FakeJobManager(found=[procrastinate_job(7, attempts=2)])
    jobs = ProcrastinateStalledJobs(manager, "motionile")

    [found] = await jobs.stalled(Queue.GENERATION, 120)

    assert found == StalledJob(id=7, task_name="generation.run_job", attempts=2, arguments={"job_id": "job-7"})
    assert manager.asked == [("generation", 120)]


async def test_procrastinate_jobs_are_retried_in_place_or_failed_and_kept_for_the_record() -> None:
    manager = FakeJobManager(found=[procrastinate_job(7, attempts=0), procrastinate_job(8, attempts=4)])
    jobs = ProcrastinateStalledJobs(manager, "motionile")
    first, second = await jobs.stalled(Queue.GENERATION, 120)

    await jobs.retry(first)
    await jobs.fail(second)

    assert manager.retried == [7]
    assert manager.finished == [(8, Status.FAILED, False)]
