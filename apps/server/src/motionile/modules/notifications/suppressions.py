from collections.abc import Collection
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor, CursorCodec, build_page
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.notifications.exceptions import SuppressionExistsError, SuppressionNotFoundError
from motionile.modules.notifications.models import EmailSuppression
from motionile.modules.notifications.repository import SuppressionRepository
from motionile.modules.notifications.suppression_schemas import (
    SuppressionCreateRequest,
    SuppressionPage,
    SuppressionQuery,
    SuppressionView,
)

AUDIT_TARGET: Final = "email_suppression"


async def suppressed_addresses(session: AsyncSession, emails: Collection[str]) -> frozenset[str]:
    return await SuppressionRepository(session).suppressed(emails)


async def forget_addresses(session: AsyncSession, emails: Collection[str]) -> int:
    return await SuppressionRepository(session).forget(emails)


def suppression_view(row: EmailSuppression) -> SuppressionView:
    return SuppressionView.model_validate(row)


class SuppressionAdminService:
    def __init__(self, session: AsyncSession, codec: CursorCodec, context: AuditContext) -> None:
        self._session = session
        self._repository = SuppressionRepository(session)
        self._codec = codec
        self._context = context

    async def page(self, admin_id: UUID | None, query: SuppressionQuery) -> SuppressionPage:
        cursor = self._codec.decode(query.cursor) if query.cursor else None
        rows = await self._repository.page(query.search, cursor, query.limit)
        items, next_cursor = build_page(
            rows, limit=query.limit, codec=self._codec, key=lambda row: Cursor(row.created_at, row.id)
        )
        await self._audit("notifications.suppressions.listed", admin_id, None, {"count": len(items)})
        return SuppressionPage(items=[suppression_view(row) for row in items], next_cursor=next_cursor)

    async def add(self, admin_id: UUID | None, request: SuppressionCreateRequest) -> SuppressionView:
        if await self._repository.suppressed([request.email]):
            raise SuppressionExistsError
        details = {"note": request.note} if request.note else {}
        await self._repository.upsert(request.email, "manual", source_event=None, details=details, created_by=admin_id)
        row = await self._repository.find(request.email)
        if row is None:
            raise SuppressionNotFoundError
        await self._audit("notifications.suppression_added", admin_id, row.id, {"reason": "manual"})
        return suppression_view(row)

    async def remove(self, admin_id: UUID | None, suppression_id: UUID) -> None:
        row = await self._repository.remove(suppression_id)
        if row is None:
            raise SuppressionNotFoundError
        await self._audit("notifications.suppression_removed", admin_id, suppression_id, {"reason": row.reason})

    async def _audit(
        self, action: str, admin_id: UUID | None, target_id: UUID | None, metadata: dict[str, object]
    ) -> None:
        await record(
            self._session,
            AuditEvent(
                action=action,
                actor_type=ActorType.ADMIN,
                actor_user_id=admin_id,
                target_type=AUDIT_TARGET,
                target_id=str(target_id) if target_id is not None else None,
                metadata=metadata,
            ),
            self._context,
        )
