from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Final
from uuid import UUID

import structlog
from procrastinate.types import JSONValue

from motionile.core.clock import Clock
from motionile.core.tasks.registry import Queue
from motionile.core.tasks.stalled import ResumableTask, Resumption
from motionile.modules.media.domain import RenderFailureCode, RenderStatus
from motionile.modules.media.pipeline.context import JobStoreFactory
from motionile.modules.media.pipeline.sweeper import terminal_message
from motionile.modules.media.ports import Transaction
from motionile.modules.media.render_events import RenderEvents
from motionile.modules.media.render_repository import Finish

UNRECOVERABLE_MESSAGE: Final = "The render worker stopped too many times and the render was ended."

logger = structlog.get_logger(__name__)


def render_id_of(arguments: Mapping[str, JSONValue]) -> UUID | None:
    value = arguments.get("render_id")
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class RenderRecoveryDeps:
    transaction: Transaction
    store_factory: JobStoreFactory
    events: RenderEvents
    clock: Clock


type RecoveryDepsSource = Callable[[], AbstractAsyncContextManager[RenderRecoveryDeps]]


class StalledRenders:
    def __init__(self, open_deps: RecoveryDepsSource) -> None:
        self._open_deps = open_deps

    async def claim(self, arguments: Mapping[str, JSONValue]) -> Resumption:
        render_id = render_id_of(arguments)
        if render_id is None:
            return Resumption.ABANDON
        async with self._open_deps() as deps, deps.transaction() as session:
            renewed = await deps.store_factory(session).renew_lease(render_id)
        logger.info("media.stalled_render_claimed", render_id=str(render_id), resumed=renewed)
        return Resumption.RESUME if renewed else Resumption.ABANDON

    async def give_up(self, arguments: Mapping[str, JSONValue]) -> None:
        render_id = render_id_of(arguments)
        if render_id is None:
            return
        async with self._open_deps() as deps:
            async with deps.transaction() as session:
                failed = await deps.store_factory(session).finish(
                    render_id,
                    Finish(
                        target=RenderStatus.FAILED,
                        at=deps.clock.now(),
                        error_code=RenderFailureCode.RENDER_STALLED.value,
                        error_message=UNRECOVERABLE_MESSAGE,
                    ),
                )
            if failed is not None:
                await deps.events.publish(terminal_message(failed))
        logger.warning("media.stalled_render_failed", render_id=str(render_id), failed=failed is not None)


def resumable_render_task(name: str, max_attempts: int, open_deps: RecoveryDepsSource) -> ResumableTask:
    renders = StalledRenders(open_deps)
    return ResumableTask(
        name=name, queue=Queue.RENDER, max_attempts=max_attempts, claim=renders.claim, give_up=renders.give_up
    )
