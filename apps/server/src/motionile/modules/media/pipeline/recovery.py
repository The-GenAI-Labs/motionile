from collections.abc import Callable, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

import structlog
from procrastinate.types import JSONValue

from motionile.core.clock import Clock
from motionile.core.tasks.registry import Queue
from motionile.core.tasks.stalled import ResumableTask, Resumption
from motionile.modules.media.domain import RenderFailureCode, RenderStatus, is_terminal
from motionile.modules.media.models import Render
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
    quiet_seconds: float


type RecoveryDepsSource = Callable[[], AbstractAsyncContextManager[RenderRecoveryDeps]]


@dataclass(frozen=True, slots=True)
class Verdict:
    outcome: Resumption
    finished: Render | None = None


class StalledRenders:
    def __init__(self, open_deps: RecoveryDepsSource) -> None:
        self._open_deps = open_deps

    async def recover(self, arguments: Mapping[str, JSONValue], exhausted: bool) -> Resumption:
        render_id = render_id_of(arguments)
        if render_id is None:
            return Resumption.ABANDON
        async with self._open_deps() as deps:
            verdict = await self._decide(deps, render_id, exhausted=exhausted)
            if verdict.finished is not None:
                await deps.events.publish(terminal_message(verdict.finished))
        logger.info(
            "media.stalled_render_recovered",
            render_id=str(render_id),
            exhausted=exhausted,
            outcome=verdict.outcome.value,
            ended=verdict.finished.status if verdict.finished is not None else None,
        )
        return verdict.outcome

    async def _decide(self, deps: RenderRecoveryDeps, render_id: UUID, *, exhausted: bool) -> Verdict:
        async with deps.transaction() as session:
            store = deps.store_factory(session)
            if not await store.idle(render_id):
                return Verdict(Resumption.SKIP)
            render = await store.get_unscoped(render_id)
            if render is None or is_terminal(RenderStatus(render.status)):
                return Verdict(Resumption.ABANDON)
            if render.cancel_requested_at is not None:
                finished = await store.finish(render_id, self._finish(deps, RenderStatus.CANCELLED, None))
                return Verdict(Resumption.ABANDON, finished)
            quiet_before = deps.clock.now() - timedelta(seconds=deps.quiet_seconds)
            if render.updated_at >= quiet_before:
                return Verdict(Resumption.SKIP)
            if exhausted:
                finished = await store.finish(render_id, self._finish(deps, RenderStatus.FAILED, UNRECOVERABLE_MESSAGE))
                return Verdict(Resumption.ABANDON, finished)
            renewed = await store.renew_lease(render_id, quiet_before)
            return Verdict(Resumption.RESUME if renewed else Resumption.SKIP)

    def _finish(self, deps: RenderRecoveryDeps, target: RenderStatus, message: str | None) -> Finish:
        code = RenderFailureCode.RENDER_STALLED.value if target is RenderStatus.FAILED else None
        return Finish(target=target, at=deps.clock.now(), error_code=code, error_message=message)


def resumable_render_task(name: str, max_attempts: int, open_deps: RecoveryDepsSource) -> ResumableTask:
    return ResumableTask(
        name=name, queue=Queue.RENDER, max_attempts=max_attempts, recover=StalledRenders(open_deps).recover
    )
