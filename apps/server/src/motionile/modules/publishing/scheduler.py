from dataclasses import dataclass
from datetime import timedelta
from typing import Final

import structlog

from motionile.modules.publishing.domain import TargetStatus
from motionile.modules.publishing.publication_support import PublicationDeps
from motionile.modules.publishing.publish_flow import PublishFlow

DUE_BATCH: Final = 50
STALLED_BATCH: Final = 100
STALL_AFTER: Final = timedelta(minutes=15)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class DispatchReport:
    started: int
    recovered: int


class Dispatcher:
    def __init__(self, deps: PublicationDeps, flow: PublishFlow) -> None:
        self._deps = deps
        self._flow = flow

    async def run_once(self) -> DispatchReport:
        now = self._deps.clock.now()
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            limits = await self._deps.runtime.limits(session)
            due = await store.due_scheduled(now, DUE_BATCH) if limits.scheduler_enabled else []
            stalled = await store.stalled_targets(now - STALL_AFTER, STALLED_BATCH)
        started = 0
        for item in due:
            try:
                started += int(await self._flow.start_scheduled(item.user_id, item.publication_id))
            except Exception:
                logger.exception("publishing.scheduled_start_failed", publication_id=str(item.publication_id))
        if stalled:
            async with self._deps.transaction() as session:
                for target in stalled:
                    if target.status is TargetStatus.UNKNOWN:
                        self._deps.dispatch.reconcile(session, target.user_id, target.publication_id, target.target_id)
                    else:
                        self._deps.dispatch.run(session, target.user_id, target.publication_id, target.target_id)
        return DispatchReport(started=started, recovered=len(stalled))
