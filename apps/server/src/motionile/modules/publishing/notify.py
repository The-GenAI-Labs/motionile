from datetime import timedelta
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.resources import Resources
from motionile.modules.notifications import Notification, enqueue_notification
from motionile.modules.publishing.domain import Platform
from motionile.modules.publishing.ports import FinishedSummary
from motionile.modules.users import UsersService

RECONNECT_NAMESPACE: Final = "publishing.reconnect_notice"
RECONNECT_QUIET_PERIOD: Final = timedelta(hours=6)
CONTEXT_VALUE_CHARS: Final = 200
MAX_TARGET_ROWS: Final = 11
STATUS_LABELS: Final = {
    "completed": "Published everywhere",
    "partially_failed": "Published to some platforms",
    "failed": "Nothing was published",
}

logger = structlog.get_logger(__name__)


def line_value(status: str, url: str | None) -> str:
    text = f"{status} {url}" if url else status
    return text[:CONTEXT_VALUE_CHARS]


class EmailNotifier:
    def __init__(self, resources: Resources) -> None:
        self._resources = resources

    def _origin(self) -> str:
        return self._resources.settings.auth.web_origin.rstrip("/")

    async def finished(self, session: AsyncSession, user_id: UUID, summary: FinishedSummary) -> None:
        email = await UsersService(session).primary_verified_email(user_id)
        if email is None:
            return
        rows: dict[str, str] = {"result": STATUS_LABELS.get(summary.status, summary.status)}
        for index, line in enumerate(summary.lines[:MAX_TARGET_ROWS]):
            key = line.platform.value if line.platform.value not in rows else f"{line.platform.value} {index + 1}"
            rows[key] = line_value(line.status, line.url)
        enqueue_notification(
            self._resources,
            session,
            Notification(
                destination=email,
                channel="email",
                template="publication_summary",
                link=f"{self._origin()}/publications/{summary.publication_id}",
                context=rows,
            ),
        )

    async def reconnect(self, session: AsyncSession, user_id: UUID, account_id: UUID, platform: Platform) -> None:
        first = await self._resources.redis_store.set_if_absent(
            self._resources.redis_store.keys.key(RECONNECT_NAMESPACE, account_id), b"1", ttl=RECONNECT_QUIET_PERIOD
        )
        if not first:
            return
        email = await UsersService(session).primary_verified_email(user_id)
        if email is None:
            return
        enqueue_notification(
            self._resources,
            session,
            Notification(
                destination=email,
                channel="email",
                template="account_reconnect",
                link=f"{self._origin()}/settings/connections?reconnect={platform.value}",
                context={"platform": platform.value},
            ),
        )
