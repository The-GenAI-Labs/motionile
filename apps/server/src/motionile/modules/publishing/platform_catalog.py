from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from datetime import date
from typing import Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.schemas import ResponseModel
from motionile.modules.publishing.domain import GLOBAL_PUBLISHING_FLAG, ConnectionKind, ContentKind, Platform
from motionile.modules.publishing.models import PlatformSpec
from motionile.modules.publishing.providers import DEFAULT_VARIANT, ProviderRegistry
from motionile.modules.publishing.repository import PublishingStore
from motionile.modules.publishing.runtime import FlagGate

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], PublishingStore]


class PlatformView(ResponseModel):
    platform: Platform
    display_name: str
    available: bool
    kind: ContentKind
    connection: Literal["oauth", "key"]
    variants: list[str]
    selects_account: bool
    verified_on: date | None = None


class PlatformListView(ResponseModel):
    items: list[PlatformView]


def verified_on(spec: PlatformSpec | None) -> date | None:
    if spec is None:
        return None
    raw = spec.metadata_.get("verifiedOn", spec.metadata_.get("verified_on"))
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw)
        except ValueError:
            return None
    return None


class PlatformCatalog:
    def __init__(
        self, transaction: Transaction, store_factory: StoreFactory, registry: ProviderRegistry, gate: FlagGate
    ) -> None:
        self._transaction = transaction
        self._store_factory = store_factory
        self._registry = registry
        self._gate = gate

    async def list_platforms(self, user_id: UUID) -> PlatformListView:
        async with self._transaction() as session:
            specs = {spec.platform: spec for spec in await self._store_factory(session).list_specs()}
            enabled_globally = await self._gate.is_enabled(session, user_id, GLOBAL_PUBLISHING_FLAG)
            items = [
                await self._view(session, user_id, platform, specs.get(platform.value), enabled_globally)
                for platform in Platform
            ]
        return PlatformListView(items=items)

    async def _view(
        self, session: AsyncSession, user_id: UUID, platform: Platform, spec: PlatformSpec | None, globally: bool
    ) -> PlatformView:
        registered = self._registry.has(platform)
        descriptor = self._registry.descriptor(platform) if registered else None
        available = (
            registered
            and spec is not None
            and spec.is_enabled
            and globally
            and await self._gate.is_enabled(session, user_id, platform.flag_key)
        )
        return PlatformView(
            platform=platform,
            display_name=spec.display_name if spec is not None else platform.value.title(),
            available=available,
            kind=platform.content_kind,
            connection="oauth" if platform.kind is ConnectionKind.OAUTH else "key",
            variants=list(descriptor.variants) if descriptor is not None else [DEFAULT_VARIANT],
            selects_account=descriptor.selects_account if descriptor is not None else False,
            verified_on=verified_on(spec),
        )
