from datetime import datetime
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.support.models import ContactMessage


class SqlContactRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def insert(  # noqa: PLR0913
        self,
        *,
        user_id: UUID | None,
        name: str,
        email: str,
        subject: str,
        body: str,
        ip: str | None,
        user_agent: str | None,
    ) -> ContactMessage:
        row = ContactMessage(
            id=new_id(),
            user_id=user_id,
            name=name,
            email=email,
            subject=subject,
            body=body,
            ip=ip,
            user_agent=user_agent,
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def get(self, message_id: UUID, *, lock: bool = False) -> ContactMessage | None:
        statement = select(ContactMessage).where(ContactMessage.id == message_id)
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def page(self, status: str | None, cursor: Cursor | None, limit: int) -> list[ContactMessage]:
        statement = select(ContactMessage)
        if status is not None:
            statement = statement.where(ContactMessage.status == status)
        statement = keyset_page(
            statement, created_at=ContactMessage.created_at, id_=ContactMessage.id, cursor=cursor, limit=limit
        )
        return list(await self.session.scalars(statement))

    async def mark(self, message_id: UUID, status: str, handled_by: UUID | None, at: datetime) -> bool:
        statement = (
            update(ContactMessage)
            .where(ContactMessage.id == message_id, ContactMessage.status == "new")
            .values(status=status, handled_by=handled_by, handled_at=at, updated_at=func.now())
            .returning(ContactMessage.id)
        )
        return (await self.session.scalar(statement)) is not None

    async def delete_for_user(self, user_id: UUID) -> int:
        result = await self.session.execute(
            delete(ContactMessage).where(ContactMessage.user_id == user_id).returning(ContactMessage.id)
        )
        return len(result.all())
