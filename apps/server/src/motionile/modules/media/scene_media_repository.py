from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Protocol, cast
from uuid import UUID

from sqlalchemy import (
    DateTime,
    Integer,
    SmallInteger,
    Text,
    Uuid,
    case,
    column,
    func,
    literal,
    select,
    table,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB, insert
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.modules.credits import UsageRecord
from motionile.modules.media.domain import AssetStatus
from motionile.modules.media.models import Asset

IMAGE_USAGE_PREFIX: Final = "media-image:"
BLOCKED_IMAGE_USAGE_PREFIX: Final = "media-image-blocked:"
SEARCH_USAGE_PREFIX: Final = "media-search:"
MAX_ATTEMPTS: Final = 5
READY: Final = "ready"
FALLBACK: Final = "fallback"
PENDING: Final = "pending"
REMOVED: Final = "removed"

SCENE_MEDIA: Final = table(
    "scene_media",
    column("id", Uuid),
    column("scene_id", Uuid),
    column("user_id", Uuid),
    column("request_key", Text),
    column("role", Text),
    column("source", Text),
    column("status", Text),
    column("asset_id", Uuid),
    column("sequence_asset_id", Uuid),
    column("variants", JSONB),
    column("attempts", SmallInteger),
    column("failure_code", Text),
    column("created_at", DateTime(timezone=True)),
    column("updated_at", DateTime(timezone=True)),
)
SCENES: Final = table(
    "scenes", column("id", Uuid), column("storyboard_id", Uuid), column("scene_key", Text), column("position", Integer)
)
STORYBOARDS: Final = table("storyboards", column("id", Uuid), column("job_id", Uuid), column("version", Integer))
JOBS: Final = table("jobs", column("id", Uuid), column("user_id", Uuid))
SCENE_MEDIA_COLUMNS: Final = (
    SCENE_MEDIA.c.id,
    SCENE_MEDIA.c.scene_id,
    SCENE_MEDIA.c.user_id,
    SCENE_MEDIA.c.request_key,
    SCENE_MEDIA.c.role,
    SCENE_MEDIA.c.source,
    SCENE_MEDIA.c.status,
    SCENE_MEDIA.c.asset_id,
    SCENE_MEDIA.c.sequence_asset_id,
    SCENE_MEDIA.c.variants,
    SCENE_MEDIA.c.attempts,
    SCENE_MEDIA.c.failure_code,
)


@dataclass(frozen=True, slots=True)
class SceneMediaRecord:
    id: UUID
    scene_id: UUID
    user_id: UUID
    request_key: str
    role: str
    source: str | None
    status: str
    asset_id: UUID | None
    sequence_asset_id: UUID | None
    variants: Mapping[str, str]
    attempts: int
    failure_code: str | None

    @property
    def ready(self) -> bool:
        return self.status == READY

    @property
    def exhausted(self) -> bool:
        return self.attempts >= MAX_ATTEMPTS


@dataclass(frozen=True, slots=True)
class JobMediaRecord:
    media: SceneMediaRecord
    scene_key: str
    position: int


@dataclass(frozen=True, slots=True)
class ReadyMedia:
    source: str
    asset_id: UUID | None
    sequence_asset_id: UUID | None
    variants: Mapping[str, str] = field(default_factory=dict[str, str])


@dataclass(frozen=True, slots=True)
class UsageAggregate:
    provider: str
    kind: str
    count: int
    cost_micros_usd: int


class SceneMediaRepository(Protocol):
    async def job_owned(self, user_id: UUID, job_id: UUID) -> bool: ...

    async def scene_owned(self, user_id: UUID, scene_id: UUID) -> bool: ...

    async def claim(self, user_id: UUID, scene_id: UUID, request_key: str, role: str) -> SceneMediaRecord: ...

    async def mark_ready(self, record_id: UUID, user_id: UUID, ready: ReadyMedia) -> None: ...

    async def mark_fallback(self, record_id: UUID, user_id: UUID, code: str) -> None: ...

    async def mark_removed(self, record_id: UUID, user_id: UUID) -> None: ...

    async def reset(self, user_id: UUID, scene_id: UUID, request_key: str) -> bool: ...

    async def job_records(self, user_id: UUID, job_id: UUID) -> list[JobMediaRecord]: ...

    async def assets(self, owner_user_id: UUID, asset_ids: Collection[UUID]) -> dict[UUID, Asset]: ...

    async def set_provenance(
        self, owner_user_id: UUID, asset_id: UUID, source: str, provenance: Mapping[str, Any] | None
    ) -> None: ...

    async def set_metadata(self, owner_user_id: UUID, asset_id: UUID, metadata: Mapping[str, Any]) -> None: ...

    async def generated_image_count(self, job_id: UUID) -> int: ...

    async def usage_since(self, since: datetime) -> list[UsageAggregate]: ...


def record_of(row: Any) -> SceneMediaRecord:
    variants = cast("dict[str, str] | None", row.variants) or {}
    return SceneMediaRecord(
        id=row.id,
        scene_id=row.scene_id,
        user_id=row.user_id,
        request_key=row.request_key,
        role=row.role,
        source=row.source,
        status=row.status,
        asset_id=row.asset_id,
        sequence_asset_id=row.sequence_asset_id,
        variants=dict(variants),
        attempts=int(row.attempts),
        failure_code=row.failure_code,
    )


def next_attempts() -> Any:
    return func.least(SCENE_MEDIA.c.attempts + 1, MAX_ATTEMPTS)


def latest_storyboard_ids(job_id: UUID) -> Any:
    latest = select(func.max(STORYBOARDS.c.version)).where(STORYBOARDS.c.job_id == job_id).scalar_subquery()
    return select(STORYBOARDS.c.id).where(STORYBOARDS.c.job_id == job_id, STORYBOARDS.c.version == latest)


class SqlSceneMediaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def job_owned(self, user_id: UUID, job_id: UUID) -> bool:
        statement = select(JOBS.c.id).where(JOBS.c.id == job_id, JOBS.c.user_id == user_id)
        return (await self._session.scalar(statement)) is not None

    async def scene_owned(self, user_id: UUID, scene_id: UUID) -> bool:
        statement = (
            select(SCENES.c.id)
            .join(STORYBOARDS, STORYBOARDS.c.id == SCENES.c.storyboard_id)
            .join(JOBS, JOBS.c.id == STORYBOARDS.c.job_id)
            .where(SCENES.c.id == scene_id, JOBS.c.user_id == user_id)
        )
        return (await self._session.scalar(statement)) is not None

    async def claim(self, user_id: UUID, scene_id: UUID, request_key: str, role: str) -> SceneMediaRecord:
        statement = (
            insert(SCENE_MEDIA)
            .values(
                id=new_id(),
                scene_id=scene_id,
                user_id=user_id,
                request_key=request_key,
                role=role,
                status=PENDING,
                variants={},
                attempts=0,
            )
            .on_conflict_do_nothing(index_elements=["scene_id", "request_key"])
        )
        await self._session.execute(statement)
        record = await self.get(user_id, scene_id, request_key, for_update=True)
        if record is None:
            raise LookupError("the scene media row is owned by another user")
        return record

    async def get(
        self, user_id: UUID, scene_id: UUID, request_key: str, *, for_update: bool = False
    ) -> SceneMediaRecord | None:
        statement = select(*SCENE_MEDIA_COLUMNS).where(
            SCENE_MEDIA.c.scene_id == scene_id,
            SCENE_MEDIA.c.request_key == request_key,
            SCENE_MEDIA.c.user_id == user_id,
        )
        if for_update:
            statement = statement.with_for_update()
        row = (await self._session.execute(statement)).first()
        return record_of(row) if row is not None else None

    async def mark_ready(self, record_id: UUID, user_id: UUID, ready: ReadyMedia) -> None:
        await self._session.execute(
            update(SCENE_MEDIA)
            .where(SCENE_MEDIA.c.id == record_id, SCENE_MEDIA.c.user_id == user_id)
            .values(
                status=READY,
                source=ready.source,
                asset_id=ready.asset_id,
                sequence_asset_id=ready.sequence_asset_id,
                variants=dict(ready.variants),
                failure_code=None,
                attempts=next_attempts(),
                updated_at=func.now(),
            )
        )

    async def mark_fallback(self, record_id: UUID, user_id: UUID, code: str) -> None:
        await self._session.execute(
            update(SCENE_MEDIA)
            .where(SCENE_MEDIA.c.id == record_id, SCENE_MEDIA.c.user_id == user_id)
            .values(
                status=FALLBACK,
                source=None,
                asset_id=None,
                sequence_asset_id=None,
                variants={},
                failure_code=code,
                attempts=next_attempts(),
                updated_at=func.now(),
            )
        )

    async def mark_removed(self, record_id: UUID, user_id: UUID) -> None:
        await self._session.execute(
            update(SCENE_MEDIA)
            .where(SCENE_MEDIA.c.id == record_id, SCENE_MEDIA.c.user_id == user_id)
            .values(
                status=REMOVED,
                source=None,
                asset_id=None,
                sequence_asset_id=None,
                variants={},
                failure_code=None,
                updated_at=func.now(),
            )
        )

    async def reset(self, user_id: UUID, scene_id: UUID, request_key: str) -> bool:
        result = await self._session.execute(
            update(SCENE_MEDIA)
            .where(
                SCENE_MEDIA.c.scene_id == scene_id,
                SCENE_MEDIA.c.request_key == request_key,
                SCENE_MEDIA.c.user_id == user_id,
            )
            .values(
                status=PENDING,
                source=None,
                asset_id=None,
                sequence_asset_id=None,
                variants={},
                failure_code=None,
                attempts=0,
                updated_at=func.now(),
            )
            .returning(SCENE_MEDIA.c.id)
        )
        return result.first() is not None

    async def job_records(self, user_id: UUID, job_id: UUID) -> list[JobMediaRecord]:
        statement = (
            select(*SCENE_MEDIA_COLUMNS, SCENES.c.scene_key, SCENES.c.position)
            .join(SCENES, SCENES.c.id == SCENE_MEDIA.c.scene_id)
            .where(
                SCENES.c.storyboard_id.in_(latest_storyboard_ids(job_id)),
                SCENE_MEDIA.c.user_id == user_id,
            )
            .order_by(SCENES.c.position, SCENE_MEDIA.c.request_key)
        )
        rows = (await self._session.execute(statement)).all()
        return [JobMediaRecord(record_of(row), row.scene_key, int(row.position)) for row in rows]

    async def assets(self, owner_user_id: UUID, asset_ids: Collection[UUID]) -> dict[UUID, Asset]:
        if not asset_ids:
            return {}
        statement = select(Asset).where(
            Asset.id.in_(list(asset_ids)),
            Asset.owner_user_id == owner_user_id,
            Asset.status == AssetStatus.READY.value,
        )
        return {asset.id: asset for asset in await self._session.scalars(statement)}

    async def set_provenance(
        self,
        owner_user_id: UUID,
        asset_id: UUID,
        source: str,
        provenance: Mapping[str, Any] | None,
    ) -> None:
        await self._session.execute(
            update(Asset)
            .where(Asset.id == asset_id, Asset.owner_user_id == owner_user_id)
            .values(provenance_source=source, provenance=dict(provenance) if provenance is not None else None)
        )

    async def set_metadata(self, owner_user_id: UUID, asset_id: UUID, metadata: Mapping[str, Any]) -> None:
        await self._session.execute(
            update(Asset)
            .where(Asset.id == asset_id, Asset.owner_user_id == owner_user_id)
            .values(metadata_=dict(metadata))
        )

    async def generated_image_count(self, job_id: UUID) -> int:
        statement = select(func.count()).where(
            UsageRecord.job_id == job_id, UsageRecord.idempotency_key.startswith(IMAGE_USAGE_PREFIX)
        )
        return int(await self._session.scalar(statement) or 0)

    async def usage_since(self, since: datetime) -> list[UsageAggregate]:
        kind = case(
            (UsageRecord.idempotency_key.startswith(IMAGE_USAGE_PREFIX), literal("generated_image")),
            else_=literal("stock_search"),
        )
        statement = (
            select(
                UsageRecord.provider,
                kind.label("kind"),
                func.count().label("total"),
                func.coalesce(func.sum(UsageRecord.cost_micros_usd), 0).label("cost"),
            )
            .where(
                UsageRecord.created_at >= since,
                (UsageRecord.idempotency_key.startswith(IMAGE_USAGE_PREFIX))
                | (UsageRecord.idempotency_key.startswith(SEARCH_USAGE_PREFIX)),
            )
            .group_by(UsageRecord.provider, kind)
            .order_by(UsageRecord.provider, kind)
        )
        rows = (await self._session.execute(statement)).all()
        return [UsageAggregate(row.provider, str(row.kind), int(row.total), int(row.cost)) for row in rows]
