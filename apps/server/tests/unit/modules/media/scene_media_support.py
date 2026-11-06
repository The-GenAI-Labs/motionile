from collections.abc import AsyncGenerator, Collection, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, cast
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.media.assets import AssetSpec, AssetView
from motionile.modules.media.domain import AssetStatus
from motionile.modules.media.models import Asset
from motionile.modules.media.scene_media_repository import (
    FALLBACK,
    MAX_ATTEMPTS,
    PENDING,
    READY,
    REMOVED,
    JobMediaRecord,
    ReadyMedia,
    SceneMediaRecord,
    UsageAggregate,
)

USER_ID = UUID("0199eb00-0000-7000-8000-00000000c001")
OTHER_ID = UUID("0199eb00-0000-7000-8000-00000000c002")
JOB_ID = UUID("0199eb00-0000-7000-8000-00000000d001")
SCENE_ID = UUID("0199eb00-0000-7000-8000-00000000e001")
NOW = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)


@asynccontextmanager
async def fake_transaction() -> AsyncGenerator[AsyncSession]:
    yield cast("AsyncSession", object())


@dataclass
class StoredBytes:
    spec: AssetSpec
    data: bytes
    view: AssetView


@dataclass
class FakeAssets:
    stored: list[StoredBytes] = field(default_factory=list[StoredBytes])

    async def store_bytes(self, session: AsyncSession, data: bytes, spec: AssetSpec) -> AssetView:
        del session
        view = AssetView(
            id=uuid4(),
            owner_user_id=spec.owner_user_id,
            kind=spec.kind,
            storage_key=spec.key,
            content_type=spec.content_type,
            size_bytes=len(data),
            sha256=b"\x00" * 32,
            duration_ms=spec.duration_ms,
            width=spec.width,
            height=spec.height,
            status=AssetStatus.READY,
            metadata=dict(spec.metadata),
            created_at=NOW,
        )
        self.stored.append(StoredBytes(spec, data, view))
        return view


def asset_row(view: AssetView, provenance: Mapping[str, Any] | None, source: str | None) -> Asset:
    asset = Asset(
        id=view.id,
        owner_user_id=view.owner_user_id,
        kind=view.kind.value,
        storage_key=view.storage_key,
        content_type=view.content_type,
        size_bytes=view.size_bytes,
        width=view.width,
        height=view.height,
        duration_ms=view.duration_ms,
        status=view.status.value,
        provenance_source=source,
        provenance=dict(provenance) if provenance is not None else None,
    )
    asset.metadata_ = dict(view.metadata)
    return asset


@dataclass
class FakeSceneMediaRepository:
    assets_by_id: dict[UUID, Asset] = field(default_factory=dict[UUID, Asset])
    records: dict[tuple[UUID, str], SceneMediaRecord] = field(default_factory=dict[tuple[UUID, str], SceneMediaRecord])
    owned_jobs: set[tuple[UUID, UUID]] = field(default_factory=set[tuple[UUID, UUID]])
    owned_scenes: set[tuple[UUID, UUID]] = field(default_factory=set[tuple[UUID, UUID]])
    scene_keys: dict[UUID, tuple[str, int]] = field(default_factory=dict[UUID, tuple[str, int]])
    generated_count: int = 0
    usage: list[UsageAggregate] = field(default_factory=list[UsageAggregate])
    provenance_writes: list[tuple[UUID, str, Mapping[str, Any] | None]] = field(
        default_factory=list[tuple[UUID, str, Mapping[str, Any] | None]]
    )
    since: list[datetime] = field(default_factory=list[datetime])

    def __call__(self, session: AsyncSession) -> "FakeSceneMediaRepository":
        del session
        return self

    def add_asset(self, asset: Asset) -> None:
        self.assets_by_id[asset.id] = asset

    async def job_owned(self, user_id: UUID, job_id: UUID) -> bool:
        return (user_id, job_id) in self.owned_jobs

    async def scene_owned(self, user_id: UUID, scene_id: UUID) -> bool:
        return (user_id, scene_id) in self.owned_scenes

    async def claim(self, user_id: UUID, scene_id: UUID, request_key: str, role: str) -> SceneMediaRecord:
        key = (scene_id, request_key)
        if key not in self.records:
            self.records[key] = SceneMediaRecord(
                uuid4(), scene_id, user_id, request_key, role, None, PENDING, None, None, {}, 0, None
            )
        return self.records[key]

    def _replace(self, record_id: UUID, **changes: Any) -> None:
        for key, record in self.records.items():
            if record.id == record_id:
                values = {name: getattr(record, name) for name in SceneMediaRecord.__dataclass_fields__}
                values.update(changes)
                self.records[key] = SceneMediaRecord(**values)

    def _attempts(self, record_id: UUID) -> int:
        record = next(record for record in self.records.values() if record.id == record_id)
        return min(record.attempts + 1, MAX_ATTEMPTS)

    async def mark_ready(self, record_id: UUID, user_id: UUID, ready: ReadyMedia) -> None:
        del user_id
        self._replace(
            record_id,
            status=READY,
            source=ready.source,
            asset_id=ready.asset_id,
            sequence_asset_id=ready.sequence_asset_id,
            variants=dict(ready.variants),
            failure_code=None,
            attempts=self._attempts(record_id),
        )

    async def mark_fallback(self, record_id: UUID, user_id: UUID, code: str) -> None:
        del user_id
        self._replace(
            record_id,
            status=FALLBACK,
            source=None,
            asset_id=None,
            sequence_asset_id=None,
            variants={},
            failure_code=code,
            attempts=self._attempts(record_id),
        )

    async def mark_removed(self, record_id: UUID, user_id: UUID) -> None:
        del user_id
        self._replace(record_id, status=REMOVED, source=None, asset_id=None, sequence_asset_id=None, variants={})

    async def reset(self, user_id: UUID, scene_id: UUID, request_key: str) -> bool:
        record = self.records.get((scene_id, request_key))
        if record is None or record.user_id != user_id:
            return False
        self._replace(record.id, status=PENDING, source=None, asset_id=None, attempts=0, failure_code=None)
        return True

    async def job_records(self, user_id: UUID, job_id: UUID) -> list[JobMediaRecord]:
        del job_id
        return [
            JobMediaRecord(record, *self.scene_keys.get(record.scene_id, ("intro", 0)))
            for record in self.records.values()
            if record.user_id == user_id
        ]

    async def assets(self, owner_user_id: UUID, asset_ids: Collection[UUID]) -> dict[UUID, Asset]:
        return {
            asset_id: self.assets_by_id[asset_id]
            for asset_id in asset_ids
            if asset_id in self.assets_by_id and self.assets_by_id[asset_id].owner_user_id == owner_user_id
        }

    async def set_provenance(
        self, owner_user_id: UUID, asset_id: UUID, source: str, provenance: Mapping[str, Any] | None
    ) -> None:
        del owner_user_id
        self.provenance_writes.append((asset_id, source, provenance))
        asset = self.assets_by_id.get(asset_id)
        if asset is not None:
            asset.provenance_source = source
            asset.provenance = dict(provenance) if provenance is not None else None

    async def set_metadata(self, owner_user_id: UUID, asset_id: UUID, metadata: Mapping[str, Any]) -> None:
        del owner_user_id
        asset = self.assets_by_id.get(asset_id)
        if asset is not None:
            asset.metadata_ = dict(metadata)

    async def generated_image_count(self, job_id: UUID) -> int:
        del job_id
        return self.generated_count

    async def usage_since(self, since: datetime) -> list[UsageAggregate]:
        self.since.append(since)
        return self.usage


@dataclass
class LinkedAssets(FakeAssets):
    repository: FakeSceneMediaRepository = field(default_factory=FakeSceneMediaRepository)

    async def store_bytes(self, session: AsyncSession, data: bytes, spec: AssetSpec) -> AssetView:
        view = await super().store_bytes(session, data, spec)
        self.repository.add_asset(asset_row(view, None, None))
        return view


@dataclass
class FakeDelivery:
    async def url_for(self, key: str, *, owner_user_id: UUID | None = None) -> str:
        return f"https://cdn.example.test/{key}?owner={owner_user_id}"
