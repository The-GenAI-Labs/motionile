from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from procrastinate.types import JSONValue
from tests.unit.modules.media.render_support import Rig, build_rig

from motionile.core.clock import FrozenClock
from motionile.core.ids import new_id
from motionile.core.tasks.registry import Queue
from motionile.core.tasks.stalled import Resumption
from motionile.modules.media.domain import RESUMABLE_RENDER_STATUSES, TERMINAL_RENDER_STATUSES, RenderStatus
from motionile.modules.media.pipeline import fail_stalled_renders
from motionile.modules.media.pipeline.recovery import (
    UNRECOVERABLE_MESSAGE,
    RenderRecoveryDeps,
    StalledRenders,
    resumable_render_task,
)

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
QUIET_SECONDS = 600.0


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return build_rig(tmp_path / "work")


def recovery(rig: Rig, now: datetime = NOW) -> StalledRenders:
    @asynccontextmanager
    async def open_deps() -> AsyncGenerator[RenderRecoveryDeps]:
        yield RenderRecoveryDeps(rig.world.transaction, rig.job_store, rig.events, FrozenClock(now), QUIET_SECONDS)

    return StalledRenders(open_deps)


async def quiet_render(rig: Rig, status: str, *, quiet_for: timedelta = timedelta(minutes=14)) -> UUID:
    render_id = await rig.queue_render()
    rig.render(render_id).status = status
    rig.render(render_id).updated_at = NOW - quiet_for
    return render_id


async def recover(rig: Rig, render_id: UUID, *, exhausted: bool = False) -> Resumption:
    return await recovery(rig).recover({"render_id": str(render_id)}, exhausted)


async def test_a_render_killed_while_capturing_renews_its_lease_so_the_sweeper_lets_it_resume(rig: Rig) -> None:
    render_id = await quiet_render(rig, "capturing")

    assert await recover(rig, render_id) is Resumption.RESUME

    assert rig.render(render_id).status == "capturing"
    swept = await fail_stalled_renders(
        rig.world.transaction, rig.job_store, rig.events, FrozenClock(datetime.now(UTC)), 900
    )
    assert swept == 0


async def test_a_queued_render_whose_worker_died_before_it_started_is_resumed(rig: Rig) -> None:
    render_id = await quiet_render(rig, "queued")

    assert await recover(rig, render_id) is Resumption.RESUME


async def test_a_render_whose_task_still_holds_its_lock_is_skipped(rig: Rig) -> None:
    render_id = await quiet_render(rig, "encoding", quiet_for=timedelta(hours=1))
    aged = rig.render(render_id).updated_at
    rig.world.busy_renders.add(render_id)

    assert await recover(rig, render_id) is Resumption.SKIP
    assert await recover(rig, render_id, exhausted=True) is Resumption.SKIP

    render = rig.render(render_id)
    assert (render.status, render.updated_at, render.error_code) == ("encoding", aged, None)


@pytest.mark.parametrize("exhausted", [False, True])
async def test_a_render_that_moved_recently_is_left_to_its_worker(rig: Rig, exhausted: bool) -> None:
    render_id = await quiet_render(rig, "capturing", quiet_for=timedelta(minutes=5))
    aged = rig.render(render_id).updated_at

    assert await recover(rig, render_id, exhausted=exhausted) is Resumption.SKIP

    render = rig.render(render_id)
    assert (render.status, render.updated_at) == ("capturing", aged)


@pytest.mark.parametrize("exhausted", [False, True])
async def test_a_render_with_a_cancellation_request_is_cancelled_instead_of_resumed(rig: Rig, exhausted: bool) -> None:
    render_id = await quiet_render(rig, "mixing", quiet_for=timedelta(minutes=1))
    rig.render(render_id).cancel_requested_at = NOW - timedelta(minutes=1)

    assert await recover(rig, render_id, exhausted=exhausted) is Resumption.ABANDON

    render = rig.render(render_id)
    assert (render.status, render.error_code, render.error_message) == ("cancelled", None, None)


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
async def test_a_finished_render_is_abandoned(rig: Rig, status: str) -> None:
    render_id = await quiet_render(rig, status)

    assert await recover(rig, render_id) is Resumption.ABANDON
    assert rig.render(render_id).status == status


@pytest.mark.parametrize("arguments", [{}, {"render_id": 3}, {"render_id": "nope"}, {"render_id": str(new_id())}])
async def test_a_task_without_a_known_render_is_abandoned(rig: Rig, arguments: dict[str, JSONValue]) -> None:
    assert await recovery(rig).recover(arguments, True) is Resumption.ABANDON


async def test_the_last_attempt_fails_the_render_once_and_tells_its_followers(rig: Rig) -> None:
    render_id = await quiet_render(rig, "encoding")

    async with rig.events.subscribe(render_id) as subscription:
        assert await recover(rig, render_id, exhausted=True) is Resumption.ABANDON
        received = None
        for _ in range(3):
            received = await subscription.next(0.2)
            if received is not None:
                break
    assert await recover(rig, render_id, exhausted=True) is Resumption.ABANDON

    render = rig.render(render_id)
    assert (render.status, render.error_code, render.error_message) == (
        "failed",
        "render_stalled",
        UNRECOVERABLE_MESSAGE,
    )
    assert render.completed_at == NOW
    assert received is not None
    assert received.status is RenderStatus.FAILED


def test_the_render_task_is_resumed_on_the_render_queue_within_its_retry_budget(rig: Rig) -> None:
    @asynccontextmanager
    async def open_deps() -> AsyncGenerator[RenderRecoveryDeps]:
        yield RenderRecoveryDeps(rig.world.transaction, rig.job_store, rig.events, FrozenClock(NOW), QUIET_SECONDS)

    task = resumable_render_task("render.run", 3, open_deps)

    assert (task.name, task.queue, task.max_attempts) == ("render.run", Queue.RENDER, 3)


def test_every_render_status_with_a_way_forward_is_resumable() -> None:
    assert set(RenderStatus) - TERMINAL_RENDER_STATUSES == RESUMABLE_RENDER_STATUSES
