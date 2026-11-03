from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import get_settings
from motionile.core.events import event_bus
from motionile.core.resources import build_resources
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.events import AccountNeedsReconnect
from motionile.modules.publishing.notify import EmailNotifier
from motionile.modules.publishing.ports import ReconnectNotifier

SUBSCRIPTION_NAME = "publishing.notify_reconnect"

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


def register_subscribers() -> None:
    event_bus.subscribe(AccountNeedsReconnect, notify_reconnect, name=SUBSCRIPTION_NAME, run_as_task=True)
