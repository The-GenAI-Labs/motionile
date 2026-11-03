from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.events import event_bus
from motionile.core.resources import build_resources
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.events import AccountNeedsReconnect
from motionile.modules.publishing.job_hooks import register_job_hooks
from motionile.modules.publishing.notify import EmailNotifier
from motionile.modules.publishing.ports import ReconnectNotifier
from motionile.modules.publishing.publication_factory import publication_deps_for
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.publish_flow import PublishFlow
from motionile.modules.publishing.user_deletion import DeletedUserCleanup
from motionile.modules.users import UserDeletionRequested

SUBSCRIPTION_NAME = "publishing.notify_reconnect"
DELETION_SUBSCRIPTION_NAME = "publishing.cancel_for_deleted_user"

logger = structlog.get_logger(__name__)

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class ReconnectMailer:
    def __init__(self, transaction: Transaction, notifier: ReconnectNotifier) -> None:
        self._transaction = transaction
        self._notifier = notifier

    async def handle(self, event: AccountNeedsReconnect) -> None:
        async with self._transaction() as session:
            await self._notifier.reconnect(session, event.user_id, event.account_id, Platform(event.platform))


async def notify_reconnect(event: AccountNeedsReconnect) -> None:
    resources = build_resources(get_settings(), application_name="motionile-publishing-notify")
    try:
        await ReconnectMailer(resources.database.transaction, EmailNotifier(resources)).handle(event)
    finally:
        await resources.aclose()


async def cancel_for_deleted_user(event: UserDeletionRequested) -> None:
    resources = build_resources(get_settings(), application_name="motionile-publishing-deletion")
    try:
        deps = publication_deps_for(resources)
        await DeletedUserCleanup(deps, PublishFlow(deps, PublicationsService(deps))).run(event.user_id)
    finally:
        await resources.aclose()


def register_subscribers() -> None:
    event_bus.subscribe(AccountNeedsReconnect, notify_reconnect, name=SUBSCRIPTION_NAME, run_as_task=True)
    event_bus.subscribe(
        UserDeletionRequested, cancel_for_deleted_user, name=DELETION_SUBSCRIPTION_NAME, run_as_task=True
    )
    register_job_hooks()
