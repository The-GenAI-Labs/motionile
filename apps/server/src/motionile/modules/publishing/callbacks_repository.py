from collections.abc import Callable, Sequence
from typing import Final, Protocol
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.audit import AuditLogEntry
from motionile.modules.publishing.models import AccountCredential, ConnectedAccount

FRESH_ROWS: Final = {"populate_existing": True}
DELETION_TARGET_TYPE: Final = "data_deletion_request"
DELETION_ACTION: Final = "publishing.data_deletion_requested"

type CallbackStoreFactory = Callable[[AsyncSession], CallbackStore]


class CallbackStore(Protocol):
    async def lock_accounts_of(self, platforms: Sequence[str], provider_user_id: str) -> list[ConnectedAccount]: ...

    async def save_account(self, account: ConnectedAccount) -> None: ...

    async def delete_credentials(self, account_id: UUID) -> bool: ...

    async def find_deletion_entry(self, confirmation_code: str) -> AuditLogEntry | None: ...


class SqlCallbackRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_accounts_of(self, platforms: Sequence[str], provider_user_id: str) -> list[ConnectedAccount]:
        statement = (
            select(ConnectedAccount)
            .where(ConnectedAccount.platform.in_(platforms), ConnectedAccount.provider_user_id == provider_user_id)
            .order_by(ConnectedAccount.id)
            .execution_options(**FRESH_ROWS)
            .with_for_update()
        )
        return list(await self._session.scalars(statement))

    async def save_account(self, account: ConnectedAccount) -> None:
        await self._session.flush()
        await self._session.refresh(account)

    async def delete_credentials(self, account_id: UUID) -> bool:
        row = await self._session.get(AccountCredential, account_id)
        if row is None:
            return False
        await self._session.delete(row)
        await self._session.flush()
        return True

    async def find_deletion_entry(self, confirmation_code: str) -> AuditLogEntry | None:
        statement = (
            select(AuditLogEntry)
            .where(
                AuditLogEntry.target_type == DELETION_TARGET_TYPE,
                AuditLogEntry.target_id == confirmation_code,
                AuditLogEntry.action == DELETION_ACTION,
            )
            .order_by(AuditLogEntry.created_at.desc())
            .limit(1)
        )
        return await self._session.scalar(statement)
