import structlog

from motionile.core.config import get_settings
from motionile.core.resources import build_resources
from motionile.core.tasks.registry import Queue, periodic_task
from motionile.modules.publishing.factory import accounts_service_for
from motionile.modules.publishing.service import RefreshReport

logger = structlog.get_logger(__name__)


async def refresh_tokens_once() -> RefreshReport:
    resources = build_resources(get_settings(), application_name="motionile-publishing-refresh")
    try:
        return await accounts_service_for(resources).refresh_due_accounts()
    finally:
        await resources.aclose()


@periodic_task(name="publishing.refresh_tokens", queue=Queue.PUBLISHING, cron="*/10 * * * *")
async def refresh_account_tokens() -> None:
    report = await refresh_tokens_once()
    logger.info("publishing.tokens_refreshed", refreshed=report.refreshed, failed=report.failed, expired=report.expired)
