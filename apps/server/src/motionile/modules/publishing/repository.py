from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.platform import FeatureFlag
from motionile.modules.publishing.domain import AccountStatus
from motionile.modules.publishing.models import AccountCredential, ConnectedAccount, PlatformSpec
from motionile.modules.publishing.vault import SealedCredentials

FRESH_ROWS: Final = {"populate_existing": True}

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], PublishingStore]


@dataclass(frozen=True, slots=True)
class RefreshCandidate:
    account_id: UUID
    user_id: UUID
    platform: str


class PublishingStore(Protocol):
    async def list_specs(self) -> list[PlatformSpec]: ...

    async def get_spec(self, platform: str, *, lock: bool = False) -> PlatformSpec | None: ...

    async def insert_spec(self, values: dict[str, Any]) -> PlatformSpec: ...

    async def save_spec(self, spec: PlatformSpec) -> None: ...

    async def ensure_flag(self, key: str, description: str) -> bool: ...

    async def page_accounts(
        self, user_id: UUID, cursor: Cursor | None, limit: int, *, include_disconnected: bool
    ) -> list[ConnectedAccount]: ...

    async def get_account(self, user_id: UUID, account_id: UUID, *, lock: bool = False) -> ConnectedAccount | None: ...

    async def find_account(self, user_id: UUID, platform: str, external_account_id: str) -> ConnectedAccount | None: ...

    async def count_live_accounts(self, user_id: UUID) -> int: ...

    async def add_account(self, account: ConnectedAccount) -> ConnectedAccount: ...

    async def save_account(self, account: ConnectedAccount) -> None: ...

    async def due_for_refresh(self, expiring_before: datetime, limit: int) -> list[RefreshCandidate]: ...

    async def get_credentials(self, account_id: UUID) -> AccountCredential | None: ...

    async def put_credentials(self, account_id: UUID, sealed: SealedCredentials) -> None: ...

    async def delete_credentials(self, account_id: UUID) -> bool: ...


class SqlPublishingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_specs(self) -> list[PlatformSpec]:
        result = await self._session.scalars(
            select(PlatformSpec).order_by(PlatformSpec.platform).execution_options(**FRESH_ROWS)
        )
        return list(result)

    async def get_spec(self, platform: str, *, lock: bool = False) -> PlatformSpec | None:
        statement = select(PlatformSpec).where(PlatformSpec.platform == platform).execution_options(**FRESH_ROWS)
        if lock:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def insert_spec(self, values: dict[str, Any]) -> PlatformSpec:
        spec = PlatformSpec(**values)
        self._session.add(spec)
        await self.save_spec(spec)
        return spec

    async def save_spec(self, spec: PlatformSpec) -> None:
        await self._session.flush()
        await self._session.refresh(spec)

    async def ensure_flag(self, key: str, description: str) -> bool:
        if await self._session.get(FeatureFlag, key) is not None:
            return False
        self._session.add(FeatureFlag(key=key, description=description, enabled=False, rollout_percentage=0, rules=[]))
        await self._session.flush()
        return True

    async def page_accounts(
        self, user_id: UUID, cursor: Cursor | None, limit: int, *, include_disconnected: bool
    ) -> list[ConnectedAccount]:
        statement = select(ConnectedAccount).where(ConnectedAccount.user_id == user_id)
        if not include_disconnected:
            statement = statement.where(ConnectedAccount.status != AccountStatus.DISCONNECTED.value)
        paged = keyset_page(
            statement, created_at=ConnectedAccount.created_at, id_=ConnectedAccount.id, cursor=cursor, limit=limit
        )
        return list(await self._session.scalars(paged))

    async def get_account(self, user_id: UUID, account_id: UUID, *, lock: bool = False) -> ConnectedAccount | None:
        statement = (
            select(ConnectedAccount)
            .where(ConnectedAccount.id == account_id, ConnectedAccount.user_id == user_id)
            .execution_options(**FRESH_ROWS)
        )
        if lock:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def find_account(self, user_id: UUID, platform: str, external_account_id: str) -> ConnectedAccount | None:
        statement = (
            select(ConnectedAccount)
            .where(
                ConnectedAccount.user_id == user_id,
                ConnectedAccount.platform == platform,
                ConnectedAccount.external_account_id == external_account_id,
            )
            .execution_options(**FRESH_ROWS)
            .with_for_update()
        )
        return await self._session.scalar(statement)

    async def count_live_accounts(self, user_id: UUID) -> int:
        statement = (
            select(func.count())
            .select_from(ConnectedAccount)
            .where(ConnectedAccount.user_id == user_id, ConnectedAccount.status != AccountStatus.DISCONNECTED.value)
        )
        return int(await self._session.scalar(statement) or 0)

    async def add_account(self, account: ConnectedAccount) -> ConnectedAccount:
        self._session.add(account)
        await self.save_account(account)
        return account

    async def save_account(self, account: ConnectedAccount) -> None:
        await self._session.flush()
        await self._session.refresh(account)

    async def due_for_refresh(self, expiring_before: datetime, limit: int) -> list[RefreshCandidate]:
        statement = (
            select(ConnectedAccount.id, ConnectedAccount.user_id, ConnectedAccount.platform)
            .where(
                ConnectedAccount.status == AccountStatus.ACTIVE.value,
                ConnectedAccount.token_expires_at.is_not(None),
                ConnectedAccount.token_expires_at <= expiring_before,
            )
            .order_by(ConnectedAccount.token_expires_at)
            .limit(limit)
        )
        rows = await self._session.execute(statement)
        return [RefreshCandidate(account_id, user_id, platform) for account_id, user_id, platform in rows.all()]

    async def get_credentials(self, account_id: UUID) -> AccountCredential | None:
        statement = (
            select(AccountCredential)
            .where(AccountCredential.connected_account_id == account_id)
            .execution_options(**FRESH_ROWS)
        )
        return await self._session.scalar(statement)

    async def put_credentials(self, account_id: UUID, sealed: SealedCredentials) -> None:
        row = await self.get_credentials(account_id)
        if row is None:
            self._session.add(
                AccountCredential(
                    connected_account_id=account_id,
                    ciphertext=sealed.ciphertext,
                    nonce=sealed.nonce,
                    key_version=sealed.key_version,
                )
            )
        else:
            row.ciphertext = sealed.ciphertext
            row.nonce = sealed.nonce
            row.key_version = sealed.key_version
        await self._session.flush()

    async def delete_credentials(self, account_id: UUID) -> bool:
        row = await self.get_credentials(account_id)
        if row is None:
            return False
        await self._session.delete(row)
        await self._session.flush()
        return True


def sealed_of(row: AccountCredential) -> SealedCredentials:
    return SealedCredentials(ciphertext=row.ciphertext, nonce=row.nonce, key_version=row.key_version)
