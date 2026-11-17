from dataclasses import dataclass
from datetime import timedelta
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.studio.domain import ACTIVE_EXPORT_STATUSES, AssetStatus, ExportStatus
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.export_service import ExportQueue, finish_export
from motionile.modules.studio.models import StudioAsset, StudioExport
from motionile.modules.studio.pipeline import deliver_export, fail_asset
from motionile.modules.studio.ports import AssetQueue
from motionile.modules.studio.service import StudioService

BATCH: Final = 100
STALLED_EXPORT_CODE: Final = "studio_export_stalled"
STALLED_EXPORT_MESSAGE: Final = "The export stopped making progress and was ended. Nothing was charged."
STALLED_ASSET_CODE: Final = "studio_asset_stalled"

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class SweepTasks:
    export: str
    screen: str
    process: str


@dataclass(slots=True)
class SweepReport:
    failed: int = 0
    redeferred: int = 0
    delivered: int = 0


@dataclass(frozen=True, slots=True)
class Queues:
    export: ExportQueue
    screen: AssetQueue
    process: AssetQueue


class StudioSweeper:
    def __init__(  # noqa: PLR0913
        self,
        studio: StudioService,
        events: StudioEvents,
        queues: Queues,
        tasks: SweepTasks,
        *,
        stall: timedelta,
        max_attempts: int,
    ) -> None:
        self._studio = studio
        self._events = events
        self._queues = queues
        self._tasks = tasks
        self._stall = stall
        self._max_attempts = max_attempts

    async def sweep_exports(self) -> SweepReport:
        report = SweepReport()
        before = self._studio.deps.clock.now() - self._stall
        async with self._studio.deps.transaction() as session:
            store = self._studio.store(session)
            stale = await store.stale_exports(before, BATCH)
            undelivered = await store.undelivered_exports(before, BATCH)
        for export_id in stale:
            await self._sweep_export(export_id, report)
        for export_id in undelivered:
            await self._deliver(export_id, report)
        logger.info(
            "studio.exports_swept", failed=report.failed, redeferred=report.redeferred, delivered=report.delivered
        )
        return report

    async def sweep_assets(self) -> SweepReport:
        report = SweepReport()
        before = self._studio.deps.clock.now() - self._stall
        async with self._studio.deps.transaction() as session:
            stale = await self._studio.store(session).stale_assets(before, BATCH)
        for asset_id in stale:
            await self._sweep_asset(asset_id, report)
        logger.info("studio.assets_swept", failed=report.failed, redeferred=report.redeferred)
        return report

    async def _sweep_export(self, export_id: UUID, report: SweepReport) -> None:
        finished: StudioExport | None = None
        before = self._studio.deps.clock.now() - self._stall
        async with self._studio.deps.transaction() as session:
            store = self._studio.store(session)
            export = await store.export_for_task(export_id, lock=True)
            if export is None or ExportStatus(export.status) not in ACTIVE_EXPORT_STATUSES:
                return
            if export.updated_at >= before or not await store.export_idle(export_id):
                return
            if await store.has_pending_task(self._tasks.export, "export_id", export_id):
                return
            if export.status == ExportStatus.QUEUED.value and export.dispatch_attempts < self._max_attempts:
                await self._redefer_export(session, export)
                report.redeferred += 1
                return
            finished = await finish_export(
                self._studio,
                session,
                export,
                ExportStatus.FAILED,
                error_code=STALLED_EXPORT_CODE,
                message=STALLED_EXPORT_MESSAGE,
            )
        if finished is not None:
            report.failed += 1
            logger.warning("studio.stalled_export_failed", export_id=str(export_id))
            await self._events.export_changed(finished.id, finished.status, finished.progress, finished.error_code)

    async def _redefer_export(self, session: AsyncSession, export: StudioExport) -> None:
        await self._studio.store(session).save_export(export.id, {"dispatch_attempts": export.dispatch_attempts + 1})
        self._queues.export.defer(session, export.id)
        logger.info("studio.stalled_export_redeferred", export_id=str(export.id))

    async def _deliver(self, export_id: UUID, report: SweepReport) -> None:
        async with self._studio.deps.transaction() as session:
            store = self._studio.store(session)
            export = await store.export_for_task(export_id, lock=True)
            if export is None or export.delivered_at is not None or export.status != ExportStatus.COMPLETED.value:
                return
            if not await store.export_idle(export_id):
                return
        if await deliver_export(self._studio, self._events, export):
            report.delivered += 1

    async def _sweep_asset(self, asset_id: UUID, report: SweepReport) -> None:
        stalled: StudioAsset | None = None
        before = self._studio.deps.clock.now() - self._stall
        async with self._studio.deps.transaction() as session:
            store = self._studio.store(session)
            asset = await store.asset_for_task(asset_id)
            if asset is None or asset.status not in {AssetStatus.PENDING.value, AssetStatus.PROCESSING.value}:
                return
            if asset.updated_at >= before or not await store.asset_idle(asset_id):
                return
            screening = asset.status == AssetStatus.PENDING.value
            task = self._tasks.screen if screening else self._tasks.process
            if await store.has_pending_task(task, "asset_id", asset_id):
                return
            if asset.dispatch_attempts < self._max_attempts:
                status = AssetStatus(asset.status)
                await store.move_asset(asset_id, [status], status, {"dispatch_attempts": asset.dispatch_attempts + 1})
                (self._queues.screen if screening else self._queues.process).defer(session, asset_id)
                report.redeferred += 1
                logger.info("studio.stalled_asset_redeferred", asset_id=str(asset_id))
                return
            stalled = asset
        await fail_asset(self._studio, self._events, stalled, STALLED_ASSET_CODE)
        report.failed += 1
