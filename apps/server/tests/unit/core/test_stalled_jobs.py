from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import pytest
from procrastinate.types import JSONValue
from pydantic import ValidationError

from motionile.core.config import RenderSettings, Settings, TaskQueueSettings, get_settings
from motionile.core.tasks.registry import TASK_MODULES, Queue
from motionile.core.tasks.stalled import (
    FAIL_JOB,
    RETRY_JOB,
    STALLED_JOBS,
    DuplicateResumableTaskError,
    RecoveryReport,
    ResumableTask,
    ResumableTasks,
    Resumption,
    StalledJob,
    StalledJobRecovery,
    arguments_of,
    thresholds_for,
)

THRESHOLDS = {Queue.GENERATION: 300.0, Queue.RENDER: 600.0}


@dataclass
class FakeQueue:
    jobs: dict[Queue, list[StalledJob]] = field(default_factory=dict[Queue, list[StalledJob]])
    retried: list[int] = field(default_factory=list[int])
    failed: list[int] = field(default_factory=list[int])
    asked: list[tuple[Queue, float]] = field(default_factory=list[tuple[Queue, float]])
    taken: set[int] = field(default_factory=set[int])
    locked: bool = False
    flights: int = 0

    @asynccontextmanager
    async def single_flight(self) -> AsyncGenerator[bool]:
        if self.locked:
            yield False
            return
        self.locked = True
        self.flights += 1
        try:
            yield True
        finally:
            self.locked = False

    async def stalled(self, queue: Queue, seconds: float) -> Sequence[StalledJob]:
        self.asked.append((queue, seconds))
        return self.jobs.get(queue, [])

    async def retry(self, job: StalledJob) -> bool:
        if job.id in self.taken:
            return False
        self.retried.append(job.id)
        return True

    async def fail(self, job: StalledJob) -> bool:
        if job.id in self.taken:
            return False
        self.failed.append(job.id)
        return True


@dataclass
class FakeAggregate:
    outcomes: dict[str, Resumption] = field(default_factory=dict[str, Resumption])
    calls: list[tuple[str, bool]] = field(default_factory=list[tuple[str, bool]])
    broken: set[str] = field(default_factory=set[str])

    async def recover(self, arguments: Mapping[str, JSONValue], exhausted: bool) -> Resumption:
        key = str(arguments["id"])
        if key in self.broken:
            raise RuntimeError("database down")
        self.calls.append((key, exhausted))
        return self.outcomes.get(key, Resumption.ABANDON)


def job(job_id: int, key: str, *, attempts: int = 0, task: str = "generation.run_job") -> StalledJob:
    return StalledJob(id=job_id, task_name=task, attempts=attempts, arguments={"id": key}, worker_id=job_id * 10)


def registry(aggregate: FakeAggregate, *, max_attempts: int = 3) -> ResumableTasks:
    tasks = ResumableTasks()
    tasks.register(
        ResumableTask(
            name="generation.run_job", queue=Queue.GENERATION, max_attempts=max_attempts, recover=aggregate.recover
        )
    )
    return tasks


async def run(queue: FakeQueue, aggregate: FakeAggregate, *, max_attempts: int = 3) -> RecoveryReport:
    return await StalledJobRecovery(queue, registry(aggregate, max_attempts=max_attempts), THRESHOLDS).run()


async def test_a_stalled_job_whose_aggregate_is_dead_is_put_back_in_the_queue() -> None:
    aggregate = FakeAggregate(outcomes={"a": Resumption.RESUME})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a")]})

    report = await run(queue, aggregate)

    assert report == RecoveryReport(resumed=1)
    assert (queue.retried, queue.failed, aggregate.calls) == ([1], [], [("a", False)])
    assert queue.asked == [(Queue.GENERATION, 300.0)]


async def test_a_job_whose_aggregate_is_still_running_is_left_doing_for_the_next_look() -> None:
    aggregate = FakeAggregate(outcomes={"a": Resumption.SKIP})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a"), job(2, "a", attempts=2)]})

    report = await run(queue, aggregate)

    assert report == RecoveryReport(skipped=2)
    assert (queue.retried, queue.failed) == ([], [])


async def test_a_stalled_job_whose_aggregate_already_ended_is_closed_without_a_retry() -> None:
    aggregate = FakeAggregate()
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "done")]})

    report = await run(queue, aggregate)

    assert report == RecoveryReport(abandoned=1)
    assert (queue.retried, queue.failed) == ([], [1])


async def test_the_last_allowed_attempt_is_reported_as_exhausted_and_never_retried() -> None:
    aggregate = FakeAggregate(outcomes={"a": Resumption.RESUME, "b": Resumption.RESUME})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a", attempts=1), job(2, "b", attempts=2)]})

    report = await run(queue, aggregate)

    assert report == RecoveryReport(resumed=1, exhausted=1)
    assert queue.retried == [1]
    assert queue.failed == [2]
    assert aggregate.calls == [("a", False), ("b", True)]


async def test_a_row_that_changed_since_it_was_read_is_neither_retried_nor_failed() -> None:
    aggregate = FakeAggregate(outcomes={"a": Resumption.RESUME, "b": Resumption.ABANDON})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a"), job(2, "b")]}, taken={1, 2})

    report = await run(queue, aggregate)

    assert report == RecoveryReport(raced=2)
    assert (queue.retried, queue.failed) == ([], [])


async def test_an_overlapping_run_does_nothing() -> None:
    aggregate = FakeAggregate(outcomes={"a": Resumption.RESUME})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a")]})
    tasks = registry(aggregate)

    async with queue.single_flight():
        overlapping = await StalledJobRecovery(queue, tasks, THRESHOLDS).run()

    assert overlapping == RecoveryReport(overlapping=True)
    assert (queue.asked, queue.retried, aggregate.calls) == ([], [], [])
    assert await StalledJobRecovery(queue, tasks, THRESHOLDS).run() == RecoveryReport(resumed=1)


async def test_jobs_of_tasks_without_a_resumption_policy_are_left_alone() -> None:
    aggregate = FakeAggregate(outcomes={"a": Resumption.RESUME})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a", task="media.check_composition")]})

    report = await run(queue, aggregate)

    assert report == RecoveryReport(unmanaged=1)
    assert (queue.retried, queue.failed, aggregate.calls) == ([], [], [])


async def test_one_job_that_cannot_be_recovered_does_not_stop_the_others() -> None:
    aggregate = FakeAggregate(outcomes={"b": Resumption.RESUME}, broken={"a"})
    queue = FakeQueue(jobs={Queue.GENERATION: [job(1, "a"), job(2, "b")]})

    report = await run(queue, aggregate)

    assert report == RecoveryReport(resumed=1)
    assert (queue.retried, queue.failed) == ([2], [])


async def test_each_queue_uses_its_own_threshold_and_a_queue_without_one_is_skipped() -> None:
    aggregate = FakeAggregate()
    tasks = registry(aggregate)
    tasks.register(ResumableTask(name="render.run", queue=Queue.RENDER, max_attempts=3, recover=aggregate.recover))
    queue = FakeQueue()

    assert await StalledJobRecovery(queue, tasks, THRESHOLDS).run() == RecoveryReport()
    assert queue.asked == [(Queue.GENERATION, 300.0), (Queue.RENDER, 600.0)]
    await StalledJobRecovery(queue, tasks, {Queue.RENDER: 600.0}).run()
    assert queue.asked[-1] == (Queue.RENDER, 600.0)


def test_a_task_name_is_registered_once() -> None:
    aggregate = FakeAggregate()
    tasks = registry(aggregate)

    with pytest.raises(DuplicateResumableTaskError):
        tasks.register(
            ResumableTask(name="generation.run_job", queue=Queue.GENERATION, max_attempts=3, recover=aggregate.recover)
        )


def test_the_recovery_task_is_loaded_by_the_workers() -> None:
    assert "motionile.core.tasks.stalled" in TASK_MODULES


def test_the_generation_and_render_tasks_share_their_retry_budget_with_recovery() -> None:
    from motionile.core.tasks.stalled import resumable_tasks  # noqa: PLC0415
    from motionile.modules.generation.tasks import GENERATION_RETRY, RESUME_JOB_TASK, RUN_JOB_TASK  # noqa: PLC0415
    from motionile.modules.media.tasks import RENDER_RETRY, RENDER_RUN_TASK  # noqa: PLC0415

    run_task, resume, render = (resumable_tasks.get(name) for name in (RUN_JOB_TASK, RESUME_JOB_TASK, RENDER_RUN_TASK))

    assert run_task is not None
    assert resume is not None
    assert render is not None
    assert (run_task.queue, run_task.max_attempts) == (Queue.GENERATION, GENERATION_RETRY.max_attempts)
    assert (resume.queue, resume.max_attempts) == (Queue.GENERATION, GENERATION_RETRY.max_attempts)
    assert (render.queue, render.max_attempts) == (Queue.RENDER, RENDER_RETRY.max_attempts)


def test_retries_and_failures_only_touch_the_row_the_recovery_saw() -> None:
    for statement in (RETRY_JOB, FAIL_JOB):
        sql = str(statement)
        assert "status = 'doing'" in sql
        assert "worker_id IS NOT DISTINCT FROM CAST(:worker_id AS bigint)" in sql
        assert "attempts = attempts + 1" in sql
    assert "NOT abort_requested" in str(RETRY_JOB)
    assert "job.worker_id IS NULL" in str(STALLED_JOBS)
    assert "event.type = 'started'" in str(STALLED_JOBS)


def test_the_stall_thresholds_outlast_the_graceful_shutdown_of_each_queue() -> None:
    assert TaskQueueSettings().stalled_generation_seconds >= 300
    assert TaskQueueSettings().stalled_render_seconds >= 600
    with pytest.raises(ValidationError):
        TaskQueueSettings(stalled_generation_seconds=299)
    with pytest.raises(ValidationError):
        TaskQueueSettings(stalled_render_seconds=599)


def test_the_render_threshold_stays_below_the_render_stall_sweeper() -> None:
    with pytest.raises(ValidationError, match="TASKS_STALLED_RENDER_SECONDS must stay below RENDER_STALL_SECONDS"):
        Settings(tasks=TaskQueueSettings(stalled_render_seconds=900), render=RenderSettings(stall_seconds=900))
    Settings(tasks=TaskQueueSettings(stalled_render_seconds=899), render=RenderSettings(stall_seconds=900))


def test_the_recovery_reads_one_threshold_per_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TASKS_STALLED_GENERATION_SECONDS", "420")
    monkeypatch.setenv("TASKS_STALLED_RENDER_SECONDS", "660")
    get_settings.cache_clear()
    try:
        assert thresholds_for() == {Queue.GENERATION: 420.0, Queue.RENDER: 660.0}
    finally:
        get_settings.cache_clear()


def test_task_arguments_are_read_as_a_mapping_or_ignored() -> None:
    assert arguments_of({"job_id": "x"}) == {"job_id": "x"}
    assert arguments_of(["not", "a", "mapping"]) == {}
