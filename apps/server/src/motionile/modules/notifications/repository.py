from collections.abc import Collection
from typing import Any
from uuid import UUID

from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.notifications.models import EmailSuppression


class SuppressionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def suppressed(self, emails: Collection[str]) -> frozenset[str]:
        if not emails:
            return frozenset()
        rows = await self.session.scalars(
            select(EmailSuppression.email).where(EmailSuppression.email.in_(list(emails)))
        )
        return frozenset(email.casefold() for email in rows)

    async def upsert(
        self,
        email: str,
        reason: str,
        *,
        source_event: str | None,
        details: dict[str, Any],
        created_by: UUID | None = None,
    ) -> bool:
        statement = insert(EmailSuppression).values(
            id=new_id(),
            email=email,
            reason=reason,
            source_event=source_event,
            details=details,
            created_by=created_by,
        )
        excluded = statement.excluded
        statement = statement.on_conflict_do_update(
            constraint="uq_email_suppressions_email",
            set_={
                "reason": case(
                    (EmailSuppression.reason == "complaint", EmailSuppression.reason), else_=excluded.reason
                ),
                "source_event": excluded.source_event,
                "details": excluded.details,
                "updated_at": func.clock_timestamp(),
            },
        ).returning(EmailSuppression.id, EmailSuppression.created_at == EmailSuppression.updated_at)
        row = (await self.session.execute(statement)).one()
        return bool(row[1])

    async def find(self, email: str) -> EmailSuppression | None:
        return await self.session.scalar(select(EmailSuppression).where(EmailSuppression.email == email))

    async def get(self, suppression_id: UUID) -> EmailSuppression | None:
        return await self.session.get(EmailSuppression, suppression_id)

    async def page(self, search: str | None, cursor: Cursor | None, limit: int) -> list[EmailSuppression]:
        statement = select(EmailSuppression)
        if search:
            statement = statement.where(EmailSuppression.email.ilike(f"{search}%"))
        statement = keyset_page(
            statement, created_at=EmailSuppression.created_at, id_=EmailSuppression.id, cursor=cursor, limit=limit
        )
        return list(await self.session.scalars(statement))

    async def remove(self, suppression_id: UUID) -> EmailSuppression | None:
        row = await self.session.get(EmailSuppression, suppression_id, with_for_update=True)
        if row is None:
            return None
        await self.session.delete(row)
        await self.session.flush()
        return row

    async def forget(self, emails: Collection[str]) -> int:
        if not emails:
            return 0
        result = await self.session.execute(
            delete(EmailSuppression).where(EmailSuppression.email.in_(list(emails))).returning(EmailSuppression.id)
        )
        return len(result.all())
