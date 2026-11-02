from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.registry import Queue, defer_after_commit, periodic_task, task
from motionile.modules.skills.factory import build_deleted_skill_purger, build_scan_runner

logger = structlog.get_logger(__name__)


def scan_lock(version_id: UUID) -> str:
    return f"skills.scan:{version_id}"


@task(name="skills.scan_version", queue=Queue.DEFAULT)
async def scan_version(version_id: str) -> None:
    resources = build_resources(get_settings(), application_name="motionile-skills-scan")
    try:
        outcome = await build_scan_runner(resources).scan(UUID(version_id))
        logger.info("skills.scan_task_done", version_id=version_id, outcome=outcome.value)
    finally:
        await resources.aclose()


def defer_scan(session: AsyncSession, version_id: UUID) -> None:
    defer_after_commit(session, scan_version, lock=scan_lock(version_id), version_id=str(version_id))


async def defer_recovered(version_id: UUID) -> None:
    await scan_version.configure(lock=scan_lock(version_id)).defer_async(version_id=str(version_id))


@periodic_task(name="skills.recover_pending", queue=Queue.DEFAULT, cron="*/10 * * * *")
async def recover_pending_scans() -> None:
    resources = build_resources(get_settings(), application_name="motionile-skills-recover")
    try:
        recovered = await build_scan_runner(resources).recover(defer_recovered)
        logger.info("skills.pending_recovered", count=recovered)
    finally:
        await resources.aclose()


@periodic_task(name="skills.purge_deleted", queue=Queue.DEFAULT, cron="43 3 * * *")
async def purge_deleted_skills() -> None:
    resources = build_resources(get_settings(), application_name="motionile-skills-purge")
    try:
        await build_deleted_skill_purger(resources).run()
    finally:
        await resources.aclose()
