from typing import Protocol
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.publishing.domain import IN_FLIGHT_TARGET_STATUSES, TargetStatus
from motionile.modules.publishing.models import ConnectedAccount, Publication, PublicationTarget
from motionile.modules.publishing.repository import FRESH_ROWS

HOLDING_STATUSES = (*(status.value for status in IN_FLIGHT_TARGET_STATUSES), TargetStatus.UNKNOWN.value)


class UserDataStore(Protocol):
    async def accounts_of(self, user_id: UUID) -> list[ConnectedAccount]: ...

    async def publications_of(self, user_id: UUID) -> list[Publication]: ...

    async def targets_of(self, user_id: UUID) -> list[PublicationTarget]: ...

    async def targets_holding_credits(self, user_id: UUID) -> list[PublicationTarget]: ...

    async def delete_publications(self, user_id: UUID) -> None: ...

    async def delete_accounts(self, user_id: UUID) -> None: ...


class SqlUserDataRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def accounts_of(self, user_id: UUID) -> list[ConnectedAccount]:
        statement = (
            select(ConnectedAccount)
            .where(ConnectedAccount.user_id == user_id)
            .order_by(ConnectedAccount.created_at, ConnectedAccount.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self._session.scalars(statement))

    async def publications_of(self, user_id: UUID) -> list[Publication]:
        statement = (
            select(Publication)
            .where(Publication.user_id == user_id)
            .order_by(Publication.created_at, Publication.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self._session.scalars(statement))

    async def targets_of(self, user_id: UUID) -> list[PublicationTarget]:
        statement = (
            select(PublicationTarget)
            .join(Publication, Publication.id == PublicationTarget.publication_id)
            .where(Publication.user_id == user_id)
            .order_by(PublicationTarget.created_at, PublicationTarget.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self._session.scalars(statement))

    async def targets_holding_credits(self, user_id: UUID) -> list[PublicationTarget]:
        statement = (
            select(PublicationTarget)
            .join(Publication, Publication.id == PublicationTarget.publication_id)
            .where(
                Publication.user_id == user_id,
                PublicationTarget.credits_reserved > 0,
                or_(PublicationTarget.reservation_id.is_not(None), PublicationTarget.status.in_(HOLDING_STATUSES)),
            )
            .order_by(PublicationTarget.created_at, PublicationTarget.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self._session.scalars(statement))

    async def delete_publications(self, user_id: UUID) -> None:
        await self._session.execute(delete(Publication).where(Publication.user_id == user_id))
        await self._session.flush()

    async def delete_accounts(self, user_id: UUID) -> None:
        await self._session.execute(delete(ConnectedAccount).where(ConnectedAccount.user_id == user_id))
        await self._session.flush()
