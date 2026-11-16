import tempfile
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Protocol
from uuid import UUID

import structlog
from procrastinate import RetryStrategy
from procrastinate.exceptions import AlreadyEnqueued
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.aggregate_lock import Aggregate, AggregateBusyError, postgres_aggregate_lease
from motionile.core.tasks.registry import Queue, defer_after_commit, periodic_task, task
from motionile.core.tasks.stalled import resumable_tasks
from motionile.modules.media.builders import assets_for, render_events_for, render_pipeline_for, speech_for
from motionile.modules.media.composition_check import CompositionCheckService, media_staging_for
from motionile.modules.media.pipeline import fail_stalled_renders as sweep_stalled_renders
from motionile.modules.media.pipeline.recovery import RenderRecoveryDeps, resumable_render_task
from motionile.modules.media.render_repository import SqlRenderJobRepository
from motionile.modules.media.runtime_asset_source import runtime_asset_sources

TTS_CACHE_RETENTION = timedelta(days=90)
RENDER_RUN_TASK = "render.run"
CHECK_COMPOSITION_TASK = "media.check_composition"
RENDER_RETRY = RetryStrategy(max_attempts=3, wait=5)
RENDER_PRIORITY = 0
CHECK_PRIORITY = 10
CHECK_RETRY = RetryStrategy(max_attempts=3, wait=5)

logger = structlog.get_logger(__name__)


class CachePruner(Protocol):
    async def prune_cache(self, older_than: datetime) -> int: ...


async def prune_unused_tts_cache(speech: CachePruner, clock: Clock) -> int:
    pruned = await speech.prune_cache(clock.now() - TTS_CACHE_RETENTION)
    logger.info("media.tts_cache_pruned", entries=pruned)
    return pruned


@task(name=RENDER_RUN_TASK, queue=Queue.RENDER, retry=RENDER_RETRY)
async def run_render(render_id: str) -> None:
    from motionile.modules.media.pipeline.toolchain import build_toolchain  # noqa: PLC0415

    settings = get_settings()
    lease = postgres_aggregate_lease(settings.database)
    async with lease(Aggregate.RENDER, UUID(render_id)) as held:
        if not held:
            logger.warning("media.render_busy", render_id=render_id)
            raise AggregateBusyError(Aggregate.RENDER, UUID(render_id))
        resources = build_resources(settings, application_name="motionile-render")
        try:
            pipeline = render_pipeline_for(resources, lambda fps: build_toolchain(settings, fps))
            await pipeline.run(UUID(render_id))
        finally:
            await resources.aclose()


@task(name=CHECK_COMPOSITION_TASK, queue=Queue.RENDER, retry=CHECK_RETRY)
async def check_composition(job_id: str, check_id: str) -> None:
    from motionile.modules.media.check_browser import check_browser_opener  # noqa: PLC0415

    settings = get_settings()
    resources = build_resources(settings, application_name="motionile-render-check")
    try:
        service = CompositionCheckService(
            resources.storage,
            check_browser_opener(
                settings,
                runtime_asset_sources.source(
                    resources.database.transaction,
                    resources.storage,
                    max_total_bytes=settings.render.max_runtime_asset_bytes,
                ),
            ),
            timeout_seconds=float(settings.render.stage_timeout_seconds),
            stage_media=media_staging_for(
                resources.database.transaction,
                assets_for(resources),
                resources.storage,
                settings.render.work_directory or Path(tempfile.gettempdir()),
            ),
        )
        await service.run(UUID(job_id), check_id)
    finally:
        await resources.aclose()


async def defer_composition_check(job_id: UUID, check_id: str) -> None:
    try:
        await check_composition.configure(queueing_lock=check_id, priority=CHECK_PRIORITY).defer_async(
            job_id=str(job_id), check_id=check_id
        )
    except AlreadyEnqueued:
        logger.info("media.composition_check_already_queued", job_id=str(job_id))


@asynccontextmanager
async def worker_recovery_deps() -> AsyncGenerator[RenderRecoveryDeps]:
    resources = build_resources(get_settings(), application_name="motionile-render-recovery")
    try:
        yield RenderRecoveryDeps(
            resources.database.transaction,
            SqlRenderJobRepository,
            render_events_for(resources),
            resources.clock,
            float(resources.settings.tasks.stalled_render_seconds),
        )
    finally:
        await resources.aclose()


resumable_tasks.register(resumable_render_task(RENDER_RUN_TASK, RENDER_RETRY.max_attempts or 1, worker_recovery_deps))


def dispatch_render(session: AsyncSession, render_id: UUID) -> None:
    defer_after_commit(session, run_render, priority=RENDER_PRIORITY, render_id=str(render_id))


@periodic_task(name="media.prune_tts_cache", queue=Queue.DEFAULT, cron="30 3 * * *")
async def prune_tts_cache() -> None:
    resources = build_resources(get_settings(), application_name="motionile-media-prune")
    try:
        await prune_unused_tts_cache(speech_for(resources), resources.clock)
    finally:
        await resources.aclose()


@periodic_task(name="media.fail_stalled_renders", queue=Queue.DEFAULT, cron="*/5 * * * *")
async def fail_stalled_renders() -> None:
    settings = get_settings()
    resources = build_resources(settings, application_name="motionile-media-sweeper")
    try:
        await sweep_stalled_renders(
            resources.database.transaction,
            SqlRenderJobRepository,
            render_events_for(resources),
            resources.clock,
            settings.render.stall_seconds,
        )
    finally:
        await resources.aclose()
