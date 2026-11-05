from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.registry import Queue, periodic_task
from motionile.modules.audit import record
from motionile.modules.generation import generation_service_for
from motionile.modules.media import AssetService, media_service_for
from motionile.modules.retention.repository import SqlRetentionRepository
from motionile.modules.retention.service import RetentionDeps, RetentionReport, RetentionService


def retention_deps_for(resources: Resources) -> RetentionDeps:
    generation = generation_service_for(resources)
    media = media_service_for(resources)
    assets = AssetService(resources.storage)

    async def delete_job(session: AsyncSession, user_id: UUID, job_id: UUID) -> None:
        await generation.delete(session, user_id, job_id)

    async def delete_asset(session: AsyncSession, owner_id: UUID | None, asset_id: UUID) -> None:
        await assets.delete(session, owner_id, asset_id)

    async def delete_render(session: AsyncSession, owner_id: UUID, render_id: UUID) -> None:
        await media.delete_render(session, owner_id, render_id)

    return RetentionDeps(
        transaction=resources.database.transaction,
        store=SqlRetentionRepository,
        clock=resources.clock,
        delete_job=delete_job,
        delete_asset=delete_asset,
        delete_render=delete_render,
        audit=record,
    )


async def run_retention(resources: Resources) -> RetentionReport:
    return await RetentionService(retention_deps_for(resources)).run()


@periodic_task(name="retention.purge", queue=Queue.DEFAULT, cron="40 2 * * *")
async def purge_expired_rows() -> None:
    resources = build_resources(get_settings(), application_name="motionile-retention")
    try:
        await run_retention(resources)
    finally:
        await resources.aclose()
