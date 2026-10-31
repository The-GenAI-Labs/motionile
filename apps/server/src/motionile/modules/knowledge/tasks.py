from uuid import UUID

import structlog
from procrastinate import RetryStrategy
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.registry import Queue, defer_after_commit, periodic_task, task
from motionile.modules.knowledge.factory import build_knowledge_service, ingestion_runner_for

INGEST_RETRY = RetryStrategy(max_attempts=3, wait=5, exponential_wait=2)

logger = structlog.get_logger(__name__)


@task(name="knowledge.ingest_source", queue=Queue.DEFAULT, retry=INGEST_RETRY)
async def ingest_source(source_id: str) -> None:
    resources = build_resources(get_settings(), application_name="motionile-knowledge-ingest")
    try:
        await ingestion_runner_for(resources).run(UUID(source_id))
    finally:
        await resources.aclose()


def defer_ingest(session: AsyncSession, source_id: UUID) -> None:
    defer_after_commit(session, ingest_source, lock=str(source_id), source_id=str(source_id))


@periodic_task(name="knowledge.purge_expired_web_sources", queue=Queue.DEFAULT, cron="43 * * * *")
async def purge_expired_web_sources() -> None:
    resources = build_resources(get_settings(), application_name="motionile-knowledge-purge")
    try:
        service = build_knowledge_service(resources, defer_ingest)
        purged = await service.purge_expired_web_sources()
        stalled = await service.fail_stalled()
        logger.info("knowledge.swept", purged_web_sources=purged, stalled_sources=stalled)
    finally:
        await resources.aclose()
