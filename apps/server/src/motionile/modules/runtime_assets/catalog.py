import hashlib
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.storage.base import Storage
from motionile.modules.runtime_assets.domain import CATALOG_LIMIT, RuntimeAssetKind
from motionile.modules.runtime_assets.exceptions import (
    RuntimeAssetIntegrityError,
    RuntimeAssetPayloadTooLargeError,
)
from motionile.modules.runtime_assets.models import RuntimeAsset
from motionile.modules.runtime_assets.repository import (
    RuntimeAssetStoreFactory,
    SqlRuntimeAssetRepository,
    Transaction,
)


@dataclass(frozen=True, slots=True)
class RuntimeAssetCatalogEntry:
    id: UUID
    slug: str
    kind: RuntimeAssetKind
    tags: tuple[str, ...]
    description: str
    licence: str


@dataclass(frozen=True, slots=True)
class RuntimeAssetBody:
    kind: RuntimeAssetKind
    content_type: str
    body: bytes = field(repr=False)


def catalog_entry(row: RuntimeAsset) -> RuntimeAssetCatalogEntry:
    return RuntimeAssetCatalogEntry(
        id=row.id,
        slug=row.slug,
        kind=cast("RuntimeAssetKind", row.kind),
        tags=tuple(row.tags),
        description=row.description,
        licence=row.licence,
    )


async def enabled_runtime_assets(
    session: AsyncSession,
    *,
    limit: int = CATALOG_LIMIT,
    store: RuntimeAssetStoreFactory = SqlRuntimeAssetRepository,
) -> tuple[RuntimeAssetCatalogEntry, ...]:
    return tuple(catalog_entry(row) for row in await store(session).enabled_catalog(limit))


class RuntimeAssetCatalog:
    def __init__(self, transaction: Transaction, store: RuntimeAssetStoreFactory = SqlRuntimeAssetRepository) -> None:
        self._transaction = transaction
        self._store = store

    async def enabled(self, limit: int = CATALOG_LIMIT) -> tuple[RuntimeAssetCatalogEntry, ...]:
        async with self._transaction() as session:
            return await enabled_runtime_assets(session, limit=limit, store=self._store)


async def read_object(storage: Storage, key: str, limit: int) -> bytes:
    received = bytearray()
    async for chunk in storage.get(key):
        received.extend(chunk)
        if len(received) > limit:
            raise RuntimeAssetIntegrityError
    return bytes(received)


class RuntimeAssetPayloads:
    def __init__(
        self,
        transaction: Transaction,
        storage: Storage,
        *,
        max_total_bytes: int,
        store: RuntimeAssetStoreFactory = SqlRuntimeAssetRepository,
    ) -> None:
        self._transaction = transaction
        self._storage = storage
        self._max_total_bytes = max_total_bytes
        self._store = store

    async def load(self, slugs: Collection[str]) -> Mapping[str, RuntimeAssetBody]:
        if not slugs:
            return {}
        async with self._transaction() as session:
            rows = await self._store(session).enabled_by_slugs(slugs)
        if sum(row.size_bytes for row in rows) > self._max_total_bytes:
            raise RuntimeAssetPayloadTooLargeError(extensions={"maxBytes": self._max_total_bytes, "assets": len(rows)})
        payloads: dict[str, RuntimeAssetBody] = {}
        for row in rows:
            body = await read_object(self._storage, row.storage_key, row.size_bytes)
            if len(body) != row.size_bytes or hashlib.sha256(body).digest() != bytes(row.sha256):
                raise RuntimeAssetIntegrityError(extensions={"slug": row.slug})
            payloads[row.slug] = RuntimeAssetBody(
                kind=cast("RuntimeAssetKind", row.kind), content_type=row.content_type, body=body
            )
        return payloads
