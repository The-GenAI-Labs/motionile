from collections.abc import AsyncGenerator, Collection, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.errors import ValidationAppError
from motionile.core.pagination import Cursor
from motionile.modules.runtime_assets.domain import CATALOG_LIMIT
from motionile.modules.runtime_assets.models import RuntimeAsset
from motionile.modules.runtime_assets.repository import NewRuntimeAsset, RuntimeAssetFilter

BASE_TIME = datetime(2026, 11, 8, 12, 0, tzinfo=UTC)


@dataclass
class RuntimeAssetWorld:
    rows: dict[UUID, RuntimeAsset] = field(default_factory=dict[UUID, RuntimeAsset])
    transactions: int = 0
    rollbacks: int = 0
    race_on_insert: bool = False

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        self.transactions += 1
        try:
            yield AsyncSession()
        except BaseException:
            self.rollbacks += 1
            raise

    def store(self, session: AsyncSession) -> "InMemoryRuntimeAssetStore":
        del session
        return InMemoryRuntimeAssetStore(self)

    def by_slug(self, slug: str) -> RuntimeAsset:
        return next(row for row in self.rows.values() if row.slug == slug)


def row_from(new: NewRuntimeAsset, created_at: datetime) -> RuntimeAsset:
    return RuntimeAsset(
        id=new.id,
        kind=new.kind,
        slug=new.slug,
        title=new.title,
        description=new.description,
        tags=list(new.tags),
        storage_key=new.storage_key,
        content_type=new.content_type,
        size_bytes=new.size_bytes,
        sha256=new.sha256,
        licence=new.licence,
        licence_url=new.licence_url,
        source_url=new.source_url,
        author=new.author,
        attribution_required=new.attribution_required,
        enabled=new.enabled,
        preview_key=new.preview_key,
        metadata_=dict(new.metadata),
        created_by=new.created_by,
        created_at=created_at,
        updated_at=created_at,
    )


class InMemoryRuntimeAssetStore:
    def __init__(self, world: RuntimeAssetWorld) -> None:
        self.world = world

    async def insert(self, row: NewRuntimeAsset) -> RuntimeAsset:
        if self.world.race_on_insert or any(item.slug == row.slug for item in self.world.rows.values()):
            raise IntegrityError("INSERT", {}, ValueError("uq_runtime_assets_slug"))
        created = row_from(row, BASE_TIME + timedelta(seconds=len(self.world.rows)))
        self.world.rows[row.id] = created
        return created

    async def get(self, asset_id: UUID) -> RuntimeAsset | None:
        return self.world.rows.get(asset_id)

    async def get_by_slug(self, slug: str) -> RuntimeAsset | None:
        return next((row for row in self.world.rows.values() if row.slug == slug), None)

    async def update(self, asset_id: UUID, values: Mapping[str, Any]) -> RuntimeAsset | None:
        row = self.world.rows.get(asset_id)
        if row is None:
            return None
        for name, value in values.items():
            setattr(row, "metadata_" if name == "metadata" else name, value)
        row.updated_at = row.updated_at + timedelta(seconds=1)
        return row

    async def page(self, asset_filter: RuntimeAssetFilter, cursor: Cursor | None, limit: int) -> list[RuntimeAsset]:
        rows = [
            row
            for row in self.world.rows.values()
            if (asset_filter.kind is None or row.kind == asset_filter.kind)
            and (asset_filter.enabled is None or row.enabled == asset_filter.enabled)
            and (cursor is None or (row.created_at, row.id) < (cursor.created_at, cursor.id))
        ]
        rows.sort(key=lambda row: (row.created_at, row.id), reverse=True)
        return rows[: limit + 1]

    async def enabled_catalog(self, limit: int = CATALOG_LIMIT) -> list[RuntimeAsset]:
        rows = sorted((row for row in self.world.rows.values() if row.enabled), key=lambda row: (row.kind, row.slug))
        return rows[:limit]

    async def enabled_by_slugs(self, slugs: Collection[str]) -> list[RuntimeAsset]:
        wanted = set(slugs)
        return sorted(
            (row for row in self.world.rows.values() if row.enabled and row.slug in wanted), key=lambda row: row.slug
        )


@dataclass
class ScriptedScreen:
    files: list[bytes] = field(default_factory=list[bytes])
    images: list[tuple[bytes, str]] = field(default_factory=list[tuple[bytes, str]])
    refuse: bytes | None = None

    async def screen_file(self, actor_id: UUID, data: bytes) -> None:
        del actor_id
        self.files.append(data)
        self._check(data)

    async def screen_image(self, actor_id: UUID, data: bytes, media_type: str) -> None:
        del actor_id
        self.images.append((data, media_type))
        self._check(data)

    def _check(self, data: bytes) -> None:
        if self.refuse is not None and self.refuse in data:
            raise ValidationAppError("Blocked.", code="malware_detected")
