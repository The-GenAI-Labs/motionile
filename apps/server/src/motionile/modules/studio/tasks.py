from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Final
from uuid import UUID

import structlog
from procrastinate import RetryStrategy
from procrastinate.types import JSONValue
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.aggregate_lock import Aggregate, AggregateBusyError, postgres_aggregate_lease
from motionile.core.tasks.registry import Queue, defer_after_commit, task
from motionile.core.tasks.stalled import ResumableTask, Resumption, resumable_tasks
from motionile.modules.studio.domain import ACTIVE_EXPORT_STATUSES, AssetStatus, ExportStatus, TranscriptStatus
from motionile.modules.studio.export_service import finish_export
from motionile.modules.studio.repository import SqlStudioRepository

PROCESS_ASSET_TASK: Final = "studio.process_asset"
RUN_EXPORT_TASK: Final = "studio.run_export"
ASSET_RETRY: Final = RetryStrategy(max_attempts=3, wait=5)
EXPORT_RETRY: Final = RetryStrategy(max_attempts=3, wait=5)
ASSET_PRIORITY: Final = 0
EXPORT_PRIORITY: Final = 0
STALLED_MESSAGE: Final = "The render worker stopped too many times and the export was ended."

logger = structlog.get_logger(__name__)


@task(name=PROCESS_ASSET_TASK, queue=Queue.RENDER, retry=ASSET_RETRY)
async def process_asset(asset_id: str) -> None:
    from motionile.modules.studio.factory import asset_processor_for  # noqa: PLC0415

    settings = get_settings()
    lease = postgres_aggregate_lease(settings.database)
    async with lease(Aggregate.STUDIO_ASSET, UUID(asset_id)) as held:
        if not held:
            raise AggregateBusyError(Aggregate.STUDIO_ASSET, UUID(asset_id))
        resources = build_resources(settings, application_name="motionile-studio-asset")
        try:
            await asset_processor_for(resources).process(UUID(asset_id))
        finally:
            await resources.aclose()


@task(name=RUN_EXPORT_TASK, queue=Queue.RENDER, retry=EXPORT_RETRY)
async def run_export(export_id: str) -> None:
    from motionile.modules.studio.factory import export_runner_for  # noqa: PLC0415

    settings = get_settings()
    lease = postgres_aggregate_lease(settings.database)
    async with lease(Aggregate.STUDIO_EXPORT, UUID(export_id)) as held:
        if not held:
            raise AggregateBusyError(Aggregate.STUDIO_EXPORT, UUID(export_id))
        resources = build_resources(settings, application_name="motionile-studio-export")
        try:
            await export_runner_for(resources).run(UUID(export_id))
        finally:
            await resources.aclose()


class AssetTaskQueue:
    def defer(self, session: AsyncSession, asset_id: UUID) -> None:
        defer_after_commit(session, process_asset, priority=ASSET_PRIORITY, asset_id=str(asset_id))


class ExportTaskQueue:
    def defer(self, session: AsyncSession, export_id: UUID) -> None:
        defer_after_commit(session, run_export, priority=EXPORT_PRIORITY, export_id=str(export_id))


def identifier(arguments: Mapping[str, JSONValue], name: str) -> UUID | None:
    value = arguments.get(name)
    if not isinstance(value, str):
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


@asynccontextmanager
async def recovery_resources() -> AsyncGenerator[Resources]:
    resources = build_resources(get_settings(), application_name="motionile-studio-recovery")
    try:
        yield resources
    finally:
        await resources.aclose()


def quiet_seconds(resources: Resources) -> timedelta:
    return timedelta(seconds=resources.settings.tasks.stalled_render_seconds)


async def recover_asset(arguments: Mapping[str, JSONValue], exhausted: bool) -> Resumption:
    asset_id = identifier(arguments, "asset_id")
    if asset_id is None:
        return Resumption.ABANDON
    async with recovery_resources() as resources, resources.database.transaction() as session:
        store = SqlStudioRepository(session)
        if not await store.asset_idle(asset_id):
            return Resumption.SKIP
        asset = await store.asset_for_task(asset_id)
        if asset is None or asset.status in {AssetStatus.READY.value, AssetStatus.FAILED.value}:
            return Resumption.ABANDON
        now = resources.clock.now()
        if exhausted:
            await store.move_asset(
                asset_id,
                [AssetStatus.PENDING, AssetStatus.PROCESSING],
                AssetStatus.FAILED,
                {"error_code": "studio_asset_stalled", "transcript_status": TranscriptStatus.NONE.value},
            )
            return Resumption.ABANDON
        renewed = await store.renew_asset(asset_id, now - quiet_seconds(resources), now)
    logger.info("studio.stalled_asset_recovered", asset_id=str(asset_id), renewed=renewed)
    return Resumption.RESUME if renewed else Resumption.SKIP


async def recover_export(arguments: Mapping[str, JSONValue], exhausted: bool) -> Resumption:
    from motionile.modules.studio.factory import studio_events_for, studio_service_for  # noqa: PLC0415

    export_id = identifier(arguments, "export_id")
    if export_id is None:
        return Resumption.ABANDON
    async with recovery_resources() as resources:
        studio = studio_service_for(resources)
        finished = None
        renewed = False
        async with resources.database.transaction() as session:
            store = studio.store(session)
            if not await store.export_idle(export_id):
                return Resumption.SKIP
            export = await store.export_for_task(export_id, lock=True)
            if export is None or ExportStatus(export.status) not in ACTIVE_EXPORT_STATUSES:
                return Resumption.ABANDON
            if export.cancel_requested_at is not None or exhausted:
                target = ExportStatus.CANCELLED if export.cancel_requested_at is not None else ExportStatus.FAILED
                code = None if target is ExportStatus.CANCELLED else "studio_export_stalled"
                finished = await finish_export(
                    studio, session, export, target, error_code=code, message=STALLED_MESSAGE
                )
            else:
                now = resources.clock.now()
                renewed = await store.renew_export(export_id, now - quiet_seconds(resources), now)
        if finished is not None:
            await studio_events_for(resources).export_changed(
                finished.id, finished.status, finished.progress, finished.error_code
            )
            return Resumption.ABANDON
    logger.info("studio.stalled_export_recovered", export_id=str(export_id), renewed=renewed)
    return Resumption.RESUME if renewed else Resumption.SKIP


resumable_tasks.register(
    ResumableTask(
        name=PROCESS_ASSET_TASK, queue=Queue.RENDER, max_attempts=ASSET_RETRY.max_attempts or 1, recover=recover_asset
    )
)
resumable_tasks.register(
    ResumableTask(
        name=RUN_EXPORT_TASK, queue=Queue.RENDER, max_attempts=EXPORT_RETRY.max_attempts or 1, recover=recover_export
    )
)
