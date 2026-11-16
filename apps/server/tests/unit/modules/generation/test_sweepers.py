from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from procrastinate.types import JSONValue
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.generation import TERMINAL, GenerationWorld
from tests.unit.modules.generation.support import Harness, storyboard_content

from motionile.core.ids import new_id
from motionile.core.tasks.stalled import Resumption
from motionile.engine.ai.job_options import JobStatus
from motionile.modules.audit import ActorType
from motionile.modules.generation.domain import PAUSED_JOB_STATUSES, RESUMABLE_JOB_STATUSES, is_terminal
from motionile.modules.generation.models import Job
from motionile.modules.generation.stall_recovery import StalledGenerationJobs
from motionile.modules.generation.sweeper_repository import SweepStore, SweptJob
from motionile.modules.generation.sweepers import APPROVAL_EXPIRED, STALLED_CODE, Sweeper
from motionile.modules.media import RenderNotFoundError, RenderStatus


class FakeSweepStore:
    def __init__(self, world: GenerationWorld) -> None:
        self._world = world

    def _page(self, rows: list[Job], after: UUID | None, limit: int) -> list[SweptJob]:
        ordered = sorted(rows, key=lambda job: job.id)
        return [SweptJob(job.id, job.user_id, job.render_id) for job in ordered if after is None or job.id > after][
            :limit
        ]

    async def stalled(self, before: datetime, after: UUID | None, limit: int) -> list[SweptJob]:
        rows = [
            job
            for job in self._world.jobs.values()
            if job.status not in {*TERMINAL, "awaiting_approval", "held"}
            and job.cancel_requested_at is None
            and job.updated_at < before
        ]
        return self._page(rows, after, limit)

    async def expired_approvals(self, before: datetime, after: UUID | None, limit: int) -> list[SweptJob]:
        rows = [
            job for job in self._world.jobs.values() if job.status == "awaiting_approval" and job.updated_at < before
        ]
        return self._page(rows, after, limit)

    async def unresumed_approvals(self, before: datetime, after: UUID | None, limit: int) -> list[SweptJob]:
        approved = {
            row.job_id for row in self._world.storyboards if row.approved_at is not None and row.approved_at < before
        }
        rows = [
            job
            for job in self._world.jobs.values()
            if job.status == "awaiting_approval" and job.cancel_requested_at is None and job.id in approved
        ]
        return self._page(rows, after, limit)

    async def cancelling(self, before: datetime, after: UUID | None, limit: int) -> list[SweptJob]:
        rows = [
            job
            for job in self._world.jobs.values()
            if job.status not in TERMINAL and job.cancel_requested_at is not None and job.updated_at < before
        ]
        return self._page(rows, after, limit)

    async def expired_holds(self, before: datetime, after: UUID | None, limit: int) -> list[SweptJob]:
        rows = [job for job in self._world.jobs.values() if job.status == "held" and job.updated_at < before]
        return self._page(rows, after, limit)

    async def locked(self, job_id: UUID) -> Job | None:
        return self._world.jobs.get(job_id)

    async def is_approved(self, job_id: UUID) -> bool:
        rows = [row for row in self._world.storyboards if row.job_id == job_id]
        latest = max(rows, key=lambda row: row.version, default=None)
        return latest is not None and latest.approved_at is not None

    async def renew_lease(self, job_id: UUID) -> bool:
        job = self._world.jobs.get(job_id)
        if job is None or job.status in TERMINAL or job.cancel_requested_at is not None:
            return False
        job.updated_at = datetime.now(UTC)
        return True

    async def idle(self, job_id: UUID) -> bool:
        return job_id not in self._world.busy_jobs


class RenderRow:
    def __init__(self, status: RenderStatus) -> None:
        self.status = status


class RecordingRenders:
    def __init__(self) -> None:
        self.cancelled: list[tuple[UUID, UUID]] = []
        self.failures: dict[UUID, Exception] = {}
        self.statuses: dict[UUID, RenderStatus] = {}

    async def cancel_render(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> object:
        del session
        if render_id in self.failures:
            raise self.failures[render_id]
        self.cancelled.append((user_id, render_id))
        return None

    async def get_render(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> RenderRow:
        del session, user_id
        status = self.statuses.get(render_id)
        if status is None:
            raise RenderNotFoundError
        return RenderRow(status)


class RecordingCompleter:
    def __init__(self) -> None:
        self.completed: list[UUID] = []

    async def complete(self, job_id: UUID) -> None:
        self.completed.append(job_id)


class Fixture:
    def __init__(self, harness: Harness) -> None:
        self.harness = harness
        self.renders = RecordingRenders()
        self.completer = RecordingCompleter()
        harness.reader.values["jobs.max_active_per_user"] = 100

        @asynccontextmanager
        async def transaction() -> AsyncGenerator[AsyncSession]:
            yield harness.session

        def store(session: AsyncSession) -> SweepStore:
            del session
            return self.store_type(harness.world)

        self.store_type: type[FakeSweepStore] = FakeSweepStore

        self.sweeper = Sweeper(
            transaction, harness.service, harness.runtime, harness.clock, self.renders, self.completer, store
        )

    async def job(self, status: str, *, render: bool = False, **values: object) -> Job:
        await self.harness.fund(500)
        view = await self.harness.service.create(
            self.harness.session, self.harness.user_id, self.harness.request(), self.harness.key()
        )
        job = self.harness.world.jobs[view.id]
        job.status = status
        job.render_id = new_id() if render else None
        for name, value in values.items():
            setattr(job, name, value)
        return job

    def age(self, job: Job, by: timedelta) -> None:
        job.updated_at = self.harness.clock.now() - by


@pytest.fixture
def fixture(harness: Harness) -> Fixture:
    return Fixture(harness)


async def test_a_job_without_progress_for_the_stage_timeout_is_failed_and_its_credits_returned(
    fixture: Fixture,
) -> None:
    stuck = await fixture.job("generating", render=True)
    fixture.age(stuck, timedelta(minutes=31))

    assert await fixture.sweeper.fail_stalled_jobs() == 1

    assert (stuck.status, stuck.error_code) == ("failed", STALLED_CODE)
    assert fixture.harness.wallet() == (500, 0)
    assert fixture.renders.cancelled == [(stuck.user_id, stuck.render_id)]
    assert fixture.harness.world.events[-1].type == "job.failed"


async def test_recent_waiting_terminal_and_cancelling_jobs_are_not_stalled(fixture: Fixture) -> None:
    recent = await fixture.job("generating")
    fixture.age(recent, timedelta(minutes=29))
    waiting = await fixture.job("awaiting_approval")
    fixture.age(waiting, timedelta(days=3))
    cancelling = await fixture.job("voicing", cancel_requested_at=fixture.harness.clock.now())
    fixture.age(cancelling, timedelta(hours=2))
    done = await fixture.job("completed", completed_at=fixture.harness.clock.now())
    fixture.age(done, timedelta(hours=2))

    assert await fixture.sweeper.fail_stalled_jobs() == 0

    assert [job.status for job in (recent, waiting, cancelling, done)] == [
        "generating",
        "awaiting_approval",
        "voicing",
        "completed",
    ]


async def test_the_stage_timeout_comes_from_the_runtime_setting(fixture: Fixture) -> None:
    job = await fixture.job("planning")
    fixture.age(job, timedelta(minutes=45))
    fixture.harness.reader.values["ai.stage_timeout_minutes"] = 60

    assert await fixture.sweeper.fail_stalled_jobs() == 0
    fixture.harness.reader.values["ai.stage_timeout_minutes"] = 30
    assert await fixture.sweeper.fail_stalled_jobs() == 1


async def test_one_job_that_cannot_be_swept_does_not_stop_the_others(fixture: Fixture) -> None:
    broken = await fixture.job("rendering", render=True)
    healthy = await fixture.job("validating")
    for job in (broken, healthy):
        fixture.age(job, timedelta(hours=1))
    fixture.renders.failures[broken.render_id or new_id()] = RuntimeError("storage down")

    assert await fixture.sweeper.fail_stalled_jobs() == 1

    assert healthy.status == "failed"


async def test_a_deleted_render_does_not_block_failing_the_job(fixture: Fixture) -> None:
    job = await fixture.job("rendering", render=True)
    fixture.age(job, timedelta(hours=1))
    fixture.renders.failures[job.render_id or new_id()] = RenderNotFoundError()

    assert await fixture.sweeper.fail_stalled_jobs() == 1
    assert job.status == "failed"


async def test_sweeping_pages_through_more_jobs_than_one_page(
    fixture: Fixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("motionile.modules.generation.sweepers.PAGE_SIZE", 2)
    jobs = [await fixture.job("generating") for _ in range(5)]
    for job in jobs:
        fixture.age(job, timedelta(hours=1))

    assert await fixture.sweeper.fail_stalled_jobs() == 5


async def test_an_approval_that_waited_too_long_is_cancelled_and_refunded(fixture: Fixture) -> None:
    waiting = await fixture.job("awaiting_approval")
    fixture.harness.world.add_storyboard(waiting, storyboard_content())
    fixture.age(waiting, timedelta(hours=169))

    assert await fixture.sweeper.cancel_expired_approvals() == 1

    assert waiting.status == "cancelled"
    assert fixture.harness.wallet() == (500, 0)
    event = fixture.harness.world.events[-1]
    assert (event.type, event.payload["code"]) == ("job.cancelled", APPROVAL_EXPIRED)


async def test_an_approval_inside_the_window_or_already_given_is_kept(fixture: Fixture) -> None:
    fresh = await fixture.job("awaiting_approval")
    fixture.age(fresh, timedelta(hours=167))
    approved = await fixture.job("awaiting_approval")
    row = fixture.harness.world.add_storyboard(approved, storyboard_content())
    row.approved_at = fixture.harness.clock.now()
    fixture.age(approved, timedelta(hours=200))

    assert await fixture.sweeper.cancel_expired_approvals() == 0

    assert (fresh.status, approved.status) == ("awaiting_approval", "awaiting_approval")


async def test_the_approval_timeout_comes_from_the_runtime_setting(fixture: Fixture) -> None:
    waiting = await fixture.job("awaiting_approval")
    fixture.age(waiting, timedelta(hours=30))
    fixture.harness.reader.values["ai.approval_timeout_hours"] = 24

    assert await fixture.sweeper.cancel_expired_approvals() == 1


async def test_a_requested_cancellation_without_progress_is_finished_and_the_render_stopped(fixture: Fixture) -> None:
    job = await fixture.job("rendering", render=True, cancel_requested_at=fixture.harness.clock.now())
    fixture.age(job, timedelta(minutes=3))

    assert await fixture.sweeper.finalize_cancelled_jobs() == 1

    assert job.status == "cancelled"
    assert fixture.harness.wallet() == (500, 0)
    assert fixture.renders.cancelled == [(job.user_id, job.render_id)]


async def test_a_cancellation_still_making_progress_is_left_to_the_pipeline(fixture: Fixture) -> None:
    job = await fixture.job("generating", cancel_requested_at=fixture.harness.clock.now())
    fixture.age(job, timedelta(seconds=90))

    assert await fixture.sweeper.finalize_cancelled_jobs() == 0
    assert job.status == "generating"


async def test_sweeping_twice_does_nothing_the_second_time(fixture: Fixture) -> None:
    job = await fixture.job("generating")
    fixture.age(job, timedelta(hours=1))

    assert await fixture.sweeper.fail_stalled_jobs() == 1
    assert await fixture.sweeper.fail_stalled_jobs() == 0


async def test_an_approved_job_whose_resume_never_ran_is_failed_and_its_credits_returned(fixture: Fixture) -> None:
    stuck = await fixture.job("awaiting_approval")
    row = fixture.harness.world.add_storyboard(stuck, storyboard_content())
    row.approved_at = fixture.harness.clock.now() - timedelta(minutes=31)
    row.approved_by = stuck.user_id

    assert await fixture.sweeper.fail_stalled_jobs() == 1

    assert (stuck.status, stuck.error_code) == ("failed", STALLED_CODE)
    assert fixture.harness.wallet() == (500, 0)
    event = fixture.harness.world.events[-1]
    assert (event.type, event.payload["code"]) == ("job.failed", STALLED_CODE)
    assert event.payload["creditsReleased"] > 0


async def test_an_approval_given_recently_is_left_for_the_resume_task(fixture: Fixture) -> None:
    waiting = await fixture.job("awaiting_approval")
    fixture.age(waiting, timedelta(hours=5))
    row = fixture.harness.world.add_storyboard(waiting, storyboard_content())
    row.approved_at = fixture.harness.clock.now() - timedelta(minutes=29)

    assert await fixture.sweeper.fail_stalled_jobs() == 0

    assert waiting.status == "awaiting_approval"
    balance, reserved = fixture.harness.wallet()
    assert (balance, reserved > 0) == (500, True)


async def test_an_unapproved_storyboard_is_never_failed_by_the_stall_sweeper(fixture: Fixture) -> None:
    waiting = await fixture.job("awaiting_approval")
    fixture.harness.world.add_storyboard(waiting, storyboard_content())
    fixture.age(waiting, timedelta(days=3))

    assert await fixture.sweeper.fail_stalled_jobs() == 0
    assert waiting.status == "awaiting_approval"


async def test_an_approved_job_that_moved_on_before_the_sweep_is_not_failed(fixture: Fixture) -> None:
    resumed = await fixture.job("awaiting_approval")
    row = fixture.harness.world.add_storyboard(resumed, storyboard_content())
    row.approved_at = fixture.harness.clock.now() - timedelta(hours=1)

    class ResumingStore(FakeSweepStore):
        async def unresumed_approvals(self, before: datetime, after: UUID | None, limit: int) -> list[SweptJob]:
            found = await super().unresumed_approvals(before, after, limit)
            resumed.status = "voicing"
            return found

    fixture.store_type = ResumingStore

    assert await fixture.sweeper.fail_stalled_jobs() == 0
    assert resumed.status == "voicing"
    assert fixture.harness.wallet()[1] > 0


async def test_an_approval_expiry_is_audited_as_the_system_not_the_user(fixture: Fixture) -> None:
    waiting = await fixture.job("awaiting_approval")
    fixture.harness.world.add_storyboard(waiting, storyboard_content())
    fixture.age(waiting, timedelta(hours=169))
    fixture.harness.audit.events.clear()

    await fixture.sweeper.cancel_expired_approvals()

    [event] = fixture.harness.audit.events
    assert (event.action, event.actor_type, event.actor_user_id) == ("job.cancelled", ActorType.SYSTEM, None)
    assert event.target_id == str(waiting.id)
    assert event.metadata["reason"] == APPROVAL_EXPIRED


async def test_finishing_a_user_requested_cancellation_is_audited_as_the_user(fixture: Fixture) -> None:
    job = await fixture.job("rendering", cancel_requested_at=fixture.harness.clock.now())
    fixture.age(job, timedelta(minutes=3))
    fixture.harness.audit.events.clear()

    await fixture.sweeper.finalize_cancelled_jobs()

    [event] = fixture.harness.audit.events
    assert (event.action, event.actor_type, event.actor_user_id) == ("job.cancelled", ActorType.USER, job.user_id)


async def test_a_held_job_is_never_failed_as_stalled(fixture: Fixture) -> None:
    held = await fixture.job("held")
    fixture.age(held, timedelta(hours=10))

    assert await fixture.sweeper.fail_stalled_jobs() == 0

    assert held.status == "held"


async def test_a_hold_past_the_review_window_fails_the_job_and_releases_its_credits(fixture: Fixture) -> None:
    expired = await fixture.job("held")
    recent = await fixture.job("held")
    fixture.age(expired, timedelta(hours=49))
    fixture.age(recent, timedelta(hours=47))

    assert await fixture.sweeper.expire_held_jobs() == 1

    assert (expired.status, expired.error_code) == ("failed", "safety_review_expired")
    assert recent.status == "held"
    assert fixture.harness.world.events[-1].type == "job.failed"


def stalled_jobs(fixture: Fixture) -> StalledGenerationJobs:
    @asynccontextmanager
    async def open_sweeper() -> AsyncGenerator[Sweeper]:
        yield fixture.sweeper

    return StalledGenerationJobs(open_sweeper)


async def recover(fixture: Fixture, job: Job, *, exhausted: bool = False) -> Resumption:
    return await stalled_jobs(fixture).recover({"job_id": str(job.id)}, exhausted)


async def test_a_job_killed_mid_stage_keeps_its_reservation_and_is_resumed_with_a_renewed_lease(
    fixture: Fixture,
) -> None:
    killed = await fixture.job("generating", render=True)
    fixture.age(killed, timedelta(minutes=10))
    aged = killed.updated_at

    assert await recover(fixture, killed) is Resumption.RESUME

    assert killed.status == "generating"
    assert killed.updated_at > aged
    balance, reserved = fixture.harness.wallet()
    assert (balance, reserved > 0) == (500, True)
    assert fixture.renders.cancelled == []


async def test_a_job_whose_task_still_holds_its_lock_is_skipped_however_old_its_heartbeat(fixture: Fixture) -> None:
    alive = await fixture.job("rendering", render=True)
    fixture.age(alive, timedelta(minutes=20))
    aged = alive.updated_at
    fixture.harness.world.busy_jobs.add(alive.id)

    assert await recover(fixture, alive) is Resumption.SKIP
    assert await recover(fixture, alive, exhausted=True) is Resumption.SKIP

    assert (alive.status, alive.updated_at, alive.error_code) == ("rendering", aged, None)
    assert fixture.renders.cancelled == []
    assert fixture.harness.wallet()[1] > 0


@pytest.mark.parametrize("status", sorted(status.value for status in PAUSED_JOB_STATUSES))
@pytest.mark.parametrize("exhausted", [False, True])
async def test_a_paused_job_is_closed_in_the_queue_without_touching_the_job(
    fixture: Fixture, status: str, exhausted: bool
) -> None:
    paused = await fixture.job(status)
    fixture.age(paused, timedelta(hours=3))
    aged = paused.updated_at

    assert await recover(fixture, paused, exhausted=exhausted) is Resumption.ABANDON

    assert (paused.status, paused.updated_at, paused.error_code) == (status, aged, None)
    assert fixture.harness.wallet()[1] > 0
    assert "job.failed" not in [event.type for event in fixture.harness.world.events]


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
async def test_a_stalled_task_of_a_finished_job_is_abandoned(fixture: Fixture, status: str) -> None:
    finished = await fixture.job(status)

    assert await recover(fixture, finished) is Resumption.ABANDON
    assert finished.status == status


@pytest.mark.parametrize("exhausted", [False, True])
async def test_a_stalled_task_of_a_job_being_cancelled_finishes_the_cancellation(
    fixture: Fixture, exhausted: bool
) -> None:
    cancelling = await fixture.job("rendering", render=True, cancel_requested_at=fixture.harness.clock.now())

    assert await recover(fixture, cancelling, exhausted=exhausted) is Resumption.ABANDON

    assert (cancelling.status, cancelling.error_code) == ("cancelled", None)
    assert fixture.harness.wallet() == (500, 0)
    assert fixture.renders.cancelled == [(cancelling.user_id, cancelling.render_id)]


@pytest.mark.parametrize("arguments", [{}, {"job_id": 7}, {"job_id": "not-a-uuid"}, {"job_id": str(new_id())}])
async def test_a_stalled_task_without_a_known_job_is_abandoned(
    fixture: Fixture, arguments: dict[str, JSONValue]
) -> None:
    assert await stalled_jobs(fixture).recover(arguments, False) is Resumption.ABANDON


async def test_the_last_attempt_fails_the_job_once_releases_its_credits_and_stops_its_render(fixture: Fixture) -> None:
    killed = await fixture.job("rendering", render=True)
    fixture.renders.statuses[killed.render_id or new_id()] = RenderStatus.CAPTURING

    assert await recover(fixture, killed, exhausted=True) is Resumption.ABANDON
    assert await recover(fixture, killed, exhausted=True) is Resumption.ABANDON

    assert (killed.status, killed.error_code) == ("failed", STALLED_CODE)
    assert fixture.harness.wallet() == (500, 0)
    assert fixture.renders.cancelled == [(killed.user_id, killed.render_id)]
    assert [event.type for event in fixture.harness.world.events].count("job.failed") == 1
    assert fixture.completer.completed == []


async def test_the_last_attempt_of_a_job_whose_render_finished_completes_it_instead_of_failing(
    fixture: Fixture,
) -> None:
    rendered = await fixture.job("rendering", render=True)
    fixture.renders.statuses[rendered.render_id or new_id()] = RenderStatus.COMPLETED

    assert await recover(fixture, rendered, exhausted=True) is Resumption.ABANDON

    assert fixture.completer.completed == [rendered.id]
    assert (rendered.status, rendered.error_code) == ("rendering", None)
    assert fixture.renders.cancelled == []
    assert fixture.harness.wallet()[1] > 0


async def test_a_completed_render_only_completes_a_job_that_is_still_rendering(fixture: Fixture) -> None:
    voicing = await fixture.job("voicing", render=True)
    fixture.renders.statuses[voicing.render_id or new_id()] = RenderStatus.COMPLETED

    assert await recover(fixture, voicing, exhausted=True) is Resumption.ABANDON

    assert fixture.completer.completed == []
    assert (voicing.status, voicing.error_code) == ("failed", STALLED_CODE)


async def test_the_last_attempt_on_a_finished_job_changes_nothing(fixture: Fixture) -> None:
    done = await fixture.job("completed", completed_at=fixture.harness.clock.now())

    assert await recover(fixture, done, exhausted=True) is Resumption.ABANDON

    assert done.status == "completed"
    assert fixture.renders.cancelled == []


def test_every_status_with_a_way_forward_except_a_pause_is_resumable() -> None:
    assert {
        status for status in JobStatus if not is_terminal(status) and status not in PAUSED_JOB_STATUSES
    } == RESUMABLE_JOB_STATUSES
    assert PAUSED_JOB_STATUSES.isdisjoint(RESUMABLE_JOB_STATUSES)
