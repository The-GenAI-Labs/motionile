from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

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


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return build_rig(tmp_path / "work")


def recovery(rig: Rig) -> StalledRenders:
    @asynccontextmanager
    async def open_deps() -> AsyncGenerator[RenderRecoveryDeps]:
        yield RenderRecoveryDeps(rig.world.transaction, rig.job_store, rig.events, FrozenClock(NOW))

    return StalledRenders(open_deps)


async def test_a_render_killed_while_capturing_renews_its_lease_so_the_sweeper_lets_it_resume(rig: Rig) -> None:
    render_id = await rig.queue_render()
    rig.render(render_id).status = "capturing"
    rig.render(render_id).updated_at = datetime.now(UTC) - timedelta(minutes=14)

    assert await recovery(rig).claim({"render_id": str(render_id)}) is Resumption.RESUME

    assert rig.render(render_id).status == "capturing"
    swept = await fail_stalled_renders(
        rig.world.transaction, rig.job_store, rig.events, FrozenClock(datetime.now(UTC)), 900
    )
    assert swept == 0


async def test_a_queued_render_whose_worker_died_before_it_started_is_resumed(rig: Rig) -> None:
    render_id = await rig.queue_render()

    assert await recovery(rig).claim({"render_id": str(render_id)}) is Resumption.RESUME


@pytest.mark.parametrize("status", ["completed", "failed", "cancelled"])
async def test_a_finished_render_is_abandoned(rig: Rig, status: str) -> None:
    render_id = await rig.queue_render()
    rig.render(render_id).status = status

    assert await recovery(rig).claim({"render_id": str(render_id)}) is Resumption.ABANDON


@pytest.mark.parametrize("arguments", [{}, {"render_id": 3}, {"render_id": "nope"}, {"render_id": str(new_id())}])
async def test_a_task_without_a_known_render_is_abandoned(rig: Rig, arguments: dict[str, JSONValue]) -> None:
    assert await recovery(rig).claim(arguments) is Resumption.ABANDON


async def test_giving_up_fails_the_render_once_and_tells_its_followers(rig: Rig) -> None:
    render_id = await rig.queue_render()
    rig.render(render_id).status = "encoding"

    async with rig.events.subscribe(render_id) as subscription:
        await recovery(rig).give_up({"render_id": str(render_id)})
        received = None
        for _ in range(3):
            received = await subscription.next(0.2)
            if received is not None:
                break
    await recovery(rig).give_up({"render_id": str(render_id)})

    render = rig.render(render_id)
    assert (render.status, render.error_code, render.error_message) == (
        "failed",
        "render_stalled",
        UNRECOVERABLE_MESSAGE,
    )
    assert render.completed_at == NOW
    assert received is not None
    assert received.status is RenderStatus.FAILED


async def test_giving_up_on_an_unknown_render_does_nothing(rig: Rig) -> None:
    await recovery(rig).give_up({"render_id": "nope"})
    await recovery(rig).give_up({"render_id": str(new_id())})


def test_the_render_task_is_resumed_on_the_render_queue_within_its_retry_budget(rig: Rig) -> None:
    @asynccontextmanager
    async def open_deps() -> AsyncGenerator[RenderRecoveryDeps]:
        yield RenderRecoveryDeps(rig.world.transaction, rig.job_store, rig.events, FrozenClock(NOW))

    task = resumable_render_task("render.run", 3, open_deps)

    assert (task.name, task.queue, task.max_attempts) == ("render.run", Queue.RENDER, 3)


def test_every_render_status_with_a_way_forward_is_resumable() -> None:
    assert set(RenderStatus) - TERMINAL_RENDER_STATUSES == RESUMABLE_RENDER_STATUSES
