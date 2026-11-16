from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.users.models import UserConsent

HISTORY_LIMIT = 100
PURGE_CONSENTS = text("SELECT motionile_purge_user_consents(CAST(:user_id AS uuid))")


class ConsentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def latest_versions(self, user_id: UUID) -> dict[str, str]:
        statement = (
            select(UserConsent.document, UserConsent.version)
            .where(UserConsent.user_id == user_id)
            .order_by(UserConsent.document, UserConsent.accepted_at.desc(), UserConsent.id.desc())
            .ext(distinct_on(UserConsent.document))
        )
        rows = await self.session.execute(statement)
        return dict(rows.all())

    async def history(self, user_id: UUID) -> list[UserConsent]:
        statement = (
            select(UserConsent)
            .where(UserConsent.user_id == user_id)
            .order_by(UserConsent.accepted_at.desc(), UserConsent.id.desc())
            .limit(HISTORY_LIMIT)
        )
        return list(await self.session.scalars(statement))

    async def add(self, consents: Sequence[UserConsent]) -> None:
        self.session.add_all(consents)
        await self.session.flush()

    async def purge(self, user_id: UUID) -> int:
        return int(await self.session.scalar(PURGE_CONSENTS, {"user_id": user_id}) or 0)
