from datetime import datetime, timedelta
from typing import Final

import structlog

from motionile.core.config import get_settings
from motionile.core.resources import Resources, build_resources
from motionile.core.tasks.registry import Queue, periodic_task
from motionile.modules.integrations.ports import RetentionCutoffs, RetentionResult
from motionile.modules.integrations.repository import SqlIntegrationsRepository

REFRESH_TOKEN_RETENTION: Final = timedelta(days=30)
GRANT_RETENTION: Final = timedelta(days=90)
API_KEY_RETENTION: Final = timedelta(days=90)
UNUSED_CLIENT_RETENTION: Final = timedelta(days=90)
USAGE_RETENTION: Final = timedelta(days=400)

logger = structlog.get_logger(__name__)


def retention_cutoffs(now: datetime) -> RetentionCutoffs:
    return RetentionCutoffs(
        refresh_tokens=now - REFRESH_TOKEN_RETENTION,
        grants=now - GRANT_RETENTION,
        api_keys=now - API_KEY_RETENTION,
        dynamic_clients=now - UNUSED_CLIENT_RETENTION,
        usage=now - USAGE_RETENTION,
    )


async def purge_integrations(resources: Resources) -> RetentionResult:
    async with resources.database.transaction() as session:
        result = await SqlIntegrationsRepository(session).purge(retention_cutoffs(resources.clock.now()))
    logger.info(
        "integrations.retention_purged",
        refresh_tokens=result.refresh_tokens,
        grants=result.grants,
        api_keys=result.api_keys,
        dynamic_clients=result.dynamic_clients,
        usage=result.usage,
    )
    return result


@periodic_task(name="integrations.purge_expired", queue=Queue.DEFAULT, cron="40 3 * * *")
async def purge_expired_integrations() -> None:
    resources = build_resources(get_settings(), application_name="motionile-integrations-retention")
    try:
        await purge_integrations(resources)
    finally:
        await resources.aclose()
