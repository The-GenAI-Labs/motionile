from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.storage.base import Storage
from motionile.modules.credits import UsageEntry
from motionile.modules.studio.repository import StoreFactory, Transaction
from motionile.modules.studio.settings import StudioSettings

type IdFactory = Callable[[], str]
type ReservationHook = Callable[[AsyncSession, UUID, int], Awaitable[None]]


class UrlSigner(Protocol):
    async def signed_url(self, key: str, ttl: timedelta, *, owner_user_id: UUID | None = None) -> str: ...


class TextScreen(Protocol):
    async def screen(self, user_id: UUID, text: str) -> None: ...


class StudioCredits(Protocol):
    async def reserve(  # noqa: PLR0913, PLR0917
        self, session: AsyncSession, user_id: UUID, amount: int, ref_type: str, ref_id: UUID, ttl: timedelta
    ) -> None: ...

    async def commit(self, session: AsyncSession, user_id: UUID, ref_type: str, ref_id: UUID, amount: int) -> int: ...

    async def release(self, session: AsyncSession, user_id: UUID, ref_type: str, ref_id: UUID) -> None: ...


class SpendAdmission(Protocol):
    async def admit(self, session: AsyncSession, user_id: UUID, amount: int, *, counts_as_job: bool = True) -> None: ...


class SpendSettlement(Protocol):
    async def settle(
        self, session: AsyncSession, reference_type: str, reference_id: UUID, *, charged: int | None, released: bool
    ) -> None: ...


class UsageRecorder(Protocol):
    async def record(self, session: AsyncSession, entry: UsageEntry) -> None: ...


class AssetQueue(Protocol):
    def defer(self, session: AsyncSession, asset_id: UUID) -> None: ...


class AssetQuota(Protocol):
    async def take(self, user_id: UUID, limit: int) -> None: ...


@dataclass(frozen=True, slots=True)
class StudioDeps:
    transaction: Transaction
    store_factory: StoreFactory
    settings: StudioSettings
    clock: Clock
    storage: Storage
    urls: UrlSigner
    url_ttl: timedelta
    screen: TextScreen
    credits: StudioCredits
    admission: SpendAdmission
    settlement: SpendSettlement
    new_id: IdFactory
