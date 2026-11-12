from collections.abc import Callable, Collection, Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.runtime_assets.domain import CATALOG_LIMIT
from motionile.modules.runtime_assets.models import RuntimeAsset

FRESH_ROWS = {"populate_existing": True}

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type RuntimeAssetStoreFactory = Callable[[AsyncSession], "RuntimeAssetStore"]


@dataclass(frozen=True, slots=True)
class NewRuntimeAsset:
    id: UUID
    kind: str
    slug: str
    title: str
    description: str
    tags: list[str]
    storage_key: str
    content_type: str
    size_bytes: int
    sha256: bytes
    licence: str
    licence_url: str
    source_url: str
    author: str
    attribution_required: bool
    enabled: bool
    preview_key: str | None
    metadata: dict[str, Any] = field(default_factory=dict[str, Any])
    created_by: UUID | None = None


@dataclass(frozen=True, slots=True)
class RuntimeAssetFilter:
    kind: str | None = None
    enabled: bool | None = None


class RuntimeAssetStore(Protocol):
    async def insert(self, row: NewRuntimeAsset) -> RuntimeAsset: ...

    async def get(self, asset_id: UUID) -> RuntimeAsset | None: ...

    async def get_by_slug(self, slug: str) -> RuntimeAsset | None: ...

    async def update(self, asset_id: UUID, values: Mapping[str, Any]) -> RuntimeAsset | None: ...

    async def page(self, asset_filter: RuntimeAssetFilter, cursor: Cursor | None, limit: int) -> list[RuntimeAsset]: ...

    async def enabled_catalog(self, limit: int = CATALOG_LIMIT) -> list[RuntimeAsset]: ...

    async def enabled_by_slugs(self, slugs: Collection[str]) -> list[RuntimeAsset]: ...


class SqlRuntimeAssetRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def insert(self, row: NewRuntimeAsset) -> RuntimeAsset:
        asset = RuntimeAsset(
            id=row.id,
            kind=row.kind,
            slug=row.slug,
            title=row.title,
            description=row.description,
            tags=list(row.tags),
            storage_key=row.storage_key,
            content_type=row.content_type,
            size_bytes=row.size_bytes,
            sha256=row.sha256,
            licence=row.licence,
            licence_url=row.licence_url,
            source_url=row.source_url,
            author=row.author,
            attribution_required=row.attribution_required,
            enabled=row.enabled,
            preview_key=row.preview_key,
            metadata_=dict(row.metadata),
            created_by=row.created_by,
        )
        self.session.add(asset)
        await self.session.flush()
        await self.session.refresh(asset)
        return asset

    async def get(self, asset_id: UUID) -> RuntimeAsset | None:
        statement = select(RuntimeAsset).where(RuntimeAsset.id == asset_id).execution_options(**FRESH_ROWS)
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def get_by_slug(self, slug: str) -> RuntimeAsset | None:
        statement = select(RuntimeAsset).where(RuntimeAsset.slug == slug).execution_options(**FRESH_ROWS)
        return (await self.session.execute(statement)).scalar_one_or_none()

    async def update(self, asset_id: UUID, values: Mapping[str, Any]) -> RuntimeAsset | None:
        await self.session.execute(update(RuntimeAsset).where(RuntimeAsset.id == asset_id).values(**values))
        return await self.get(asset_id)

    async def page(self, asset_filter: RuntimeAssetFilter, cursor: Cursor | None, limit: int) -> list[RuntimeAsset]:
        statement = select(RuntimeAsset)
        if asset_filter.kind is not None:
            statement = statement.where(RuntimeAsset.kind == asset_filter.kind)
        if asset_filter.enabled is not None:
            statement = statement.where(RuntimeAsset.enabled.is_(asset_filter.enabled))
        paged = keyset_page(
            statement, created_at=RuntimeAsset.created_at, id_=RuntimeAsset.id, cursor=cursor, limit=limit
        ).execution_options(**FRESH_ROWS)
        return list((await self.session.execute(paged)).scalars().all())

    async def enabled_catalog(self, limit: int = CATALOG_LIMIT) -> list[RuntimeAsset]:
        statement = (
            select(RuntimeAsset)
            .where(RuntimeAsset.enabled.is_(True))
            .order_by(RuntimeAsset.kind, RuntimeAsset.slug)
            .limit(limit)
        )
        return list((await self.session.execute(statement)).scalars().all())

    async def enabled_by_slugs(self, slugs: Collection[str]) -> list[RuntimeAsset]:
        if not slugs:
            return []
        statement = (
            select(RuntimeAsset)
            .where(RuntimeAsset.enabled.is_(True), RuntimeAsset.slug.in_(sorted(set(slugs))))
            .order_by(RuntimeAsset.slug)
        )
        return list((await self.session.execute(statement)).scalars().all())
