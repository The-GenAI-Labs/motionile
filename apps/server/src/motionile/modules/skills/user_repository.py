from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Final, Protocol, cast
from uuid import UUID

from sqlalchemy import ColumnElement, Float, Select, column, delete, exists, func, select, table, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor, keyset_page
from motionile.engine.ai.ports import SkillLayer
from motionile.modules.media import Asset
from motionile.modules.skills.models import Skill, SkillEmbedding, SkillFile, SkillVersion
from motionile.modules.skills.user_domain import PROMPT_CONTENT_TYPES, USER_VISIBILITY, ScanStatus
from motionile.modules.skills.user_schemas import SystemSkillView

ACTIVE_STATUS: Final = "active"
DRAFT_STATUS: Final = "draft"
USER_LOCK_NAMESPACE: Final = "skills.user"
COSINE_DISTANCE: Final = "<=>"

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type UserStoreFactory = Callable[[AsyncSession], UserSkillStore]


@dataclass(frozen=True, slots=True)
class UserSkillRecord:
    id: UUID
    slug: str
    name: str
    description: str
    layer: str
    is_enabled: bool
    status: str
    current_version_id: UUID | None
    current_version: int | None
    latest_version: int
    latest_scan_status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class StoredFile:
    id: UUID
    path: str
    asset_id: UUID
    content_type: str
    size_bytes: int
    sha256: bytes
    storage_key: str


@dataclass(frozen=True, slots=True)
class VersionRow:
    id: UUID
    skill_id: UUID
    version: int
    scan_status: str
    layer: str
    checksum: bytes
    body: str = field(repr=False)
    frontmatter: dict[str, Any]
    scan_report: dict[str, Any] | None
    warnings: list[dict[str, Any]]
    override_reason: str | None
    created_at: datetime
    scanned_at: datetime | None
    activated_at: datetime | None


@dataclass(frozen=True, slots=True)
class ScanTarget:
    version_id: UUID
    skill_id: UUID
    user_id: UUID
    version: int
    scan_status: str
    name: str
    description: str
    body: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class FlaggedRow:
    version_id: UUID
    skill_id: UUID
    owner_user_id: UUID
    slug: str
    version: int
    layer: str
    created_at: datetime
    scanned_at: datetime | None
    report: dict[str, Any] | None
    body: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class PurgeTarget:
    skill_id: UUID
    user_id: UUID
    version_ids: tuple[UUID, ...]


@dataclass(frozen=True, slots=True)
class NewUserSkill:
    user_id: UUID
    slug: str
    name: str
    description: str
    layer: str


@dataclass(frozen=True, slots=True)
class NewUserVersion:
    skill_id: UUID
    user_id: UUID
    number: int
    body: str = field(repr=False)
    frontmatter: dict[str, Any]
    checksum: bytes
    layer: str
    warnings: list[dict[str, str]]


@dataclass(frozen=True, slots=True)
class NewStoredFile:
    version_id: UUID
    path: str
    asset_id: UUID
    content_type: str
    size_bytes: int
    sha256: bytes


@dataclass(frozen=True, slots=True)
class CandidateRow:
    skill_id: UUID
    slug: str
    name: str
    description: str
    layer: str
    version_id: UUID
    body_length: int
    similarity: float | None


@dataclass(frozen=True, slots=True)
class PinRow:
    skill_id: UUID
    slug: str
    layer: str
    is_enabled: bool
    version_id: UUID | None
    scan_status: str | None
    body_length: int
    file_chars: int
    system: bool


@dataclass(frozen=True, slots=True)
class LoadRow:
    candidate: CandidateRow
    body: str = field(repr=False)
    tokens: str


class UserSkillStore(Protocol):
    async def lock_user(self, user_id: UUID) -> None: ...

    async def count_skills(self, user_id: UUID) -> int: ...

    async def slug_taken(self, user_id: UUID, slug: str) -> bool: ...

    async def insert_skill(self, row: NewUserSkill) -> UUID: ...

    async def lock_skill(self, user_id: UUID, skill_id: UUID) -> UserSkillRecord | None: ...

    async def record_of(self, user_id: UUID, skill_id: UUID) -> UserSkillRecord | None: ...

    async def page(
        self, user_id: UUID, layer: str | None, cursor: Cursor | None, limit: int
    ) -> list[UserSkillRecord]: ...

    async def latest_number(self, skill_id: UUID) -> int: ...

    async def insert_version(self, row: NewUserVersion) -> UUID: ...

    async def insert_file(self, row: NewStoredFile) -> None: ...

    async def versions_of(self, user_id: UUID, skill_id: UUID) -> list[VersionRow]: ...

    async def version_of(self, user_id: UUID, skill_id: UUID, number: int) -> VersionRow | None: ...

    async def files_of(self, user_id: UUID, version_id: UUID) -> list[StoredFile]: ...

    async def version_count(self, skill_id: UUID) -> int: ...

    async def stored_bytes(self, user_id: UUID) -> int: ...

    async def prune_versions(self, user_id: UUID, skill_id: UUID, count: int) -> list[UUID]: ...

    async def scan_target(self, version_id: UUID) -> ScanTarget | None: ...

    async def finish_scan(
        self, version_id: UUID, status: str, report: dict[str, Any], scanned_at: datetime
    ) -> bool: ...

    async def activate(self, version_id: UUID) -> bool: ...

    async def roll_back(self, user_id: UUID, skill_id: UUID, number: int) -> bool: ...

    async def set_enabled(self, user_id: UUID, skill_id: UUID, enabled: bool) -> None: ...

    async def soft_delete(self, user_id: UUID, skill_id: UUID, now: datetime) -> None: ...

    async def upsert_embedding(self, version_id: UUID, vector: Sequence[float], model: str) -> None: ...

    async def has_embedding(self, version_id: UUID) -> bool: ...

    async def pending_versions(self, older_than: datetime, newer_than: datetime, limit: int) -> list[UUID]: ...

    async def flagged_page(self, cursor: Cursor | None, limit: int) -> list[FlaggedRow]: ...

    async def override(self, version_id: UUID, admin_id: UUID, reason: str) -> bool: ...

    async def nearest(
        self, user_id: UUID, layer: str, embedding: Sequence[float], limit: int
    ) -> list[CandidateRow]: ...

    async def by_ids(self, user_id: UUID, ids: Sequence[UUID]) -> list[CandidateRow]: ...

    async def loadable(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadRow]: ...

    async def pin_rows(self, user_id: UUID, ids: Sequence[UUID]) -> list[PinRow]: ...

    async def export_rows(self, user_id: UUID) -> list[tuple[UserSkillRecord, list[VersionRow]]]: ...

    async def system_summaries(self, layer: str | None) -> list[SystemSkillView]: ...

    async def purgeable(self, deleted_before: datetime, limit: int) -> list[PurgeTarget]: ...

    async def hard_delete(self, skill_id: UUID) -> None: ...


def owned_filters(user_id: UUID) -> tuple[ColumnElement[bool], ...]:
    return (Skill.owner_user_id == user_id, Skill.visibility == USER_VISIBILITY, Skill.deleted_at.is_(None))


def usable_filters(user_id: UUID) -> tuple[ColumnElement[bool], ...]:
    return (
        *owned_filters(user_id),
        Skill.is_enabled.is_(True),
        Skill.status == ACTIVE_STATUS,
        SkillVersion.scan_status == ScanStatus.PASSED.value,
    )


def candidate(values: Any, similarity: float | None) -> CandidateRow:
    return CandidateRow(
        skill_id=values.skill_id,
        slug=values.slug,
        name=values.name,
        description=values.description,
        layer=values.layer,
        version_id=values.version_id,
        body_length=values.body_length,
        similarity=similarity,
    )


def version_row(version: SkillVersion) -> VersionRow:
    return VersionRow(
        id=version.id,
        skill_id=version.skill_id,
        version=version.version,
        scan_status=version.scan_status,
        layer=version.layer,
        checksum=bytes(version.checksum),
        body=version.body_md,
        frontmatter=dict(version.frontmatter),
        scan_report=dict(version.scan_report) if version.scan_report is not None else None,
        warnings=[dict(item) for item in version.warnings],
        override_reason=version.override_reason,
        created_at=version.created_at,
        scanned_at=version.scanned_at,
        activated_at=version.activated_at,
    )


class SqlUserSkillRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def lock_user(self, user_id: UUID) -> None:
        await self._session.execute(
            select(func.pg_advisory_xact_lock(func.hashtext(f"{USER_LOCK_NAMESPACE}:{user_id}")))
        )

    async def count_skills(self, user_id: UUID) -> int:
        statement = select(func.count()).select_from(Skill).where(*owned_filters(user_id))
        return int(await self._session.scalar(statement) or 0)

    async def slug_taken(self, user_id: UUID, slug: str) -> bool:
        statement = select(Skill.id).where(*owned_filters(user_id), Skill.slug == slug).limit(1)
        return await self._session.scalar(statement) is not None

    async def insert_skill(self, row: NewUserSkill) -> UUID:
        skill = Skill(
            id=new_id(),
            owner_user_id=row.user_id,
            slug=row.slug,
            name=row.name,
            description=row.description,
            layer=row.layer,
            visibility=USER_VISIBILITY,
            status=DRAFT_STATUS,
            is_enabled=True,
        )
        self._session.add(skill)
        await self._session.flush()
        return skill.id

    def _records_statement(self) -> Select[*tuple[Any, ...]]:
        latest = (
            select(SkillVersion.skill_id, func.max(SkillVersion.version).label("latest"))
            .group_by(SkillVersion.skill_id)
            .subquery()
        )
        newest = SkillVersion.__table__.alias("newest")
        current = SkillVersion.__table__.alias("current")
        return (
            select(
                Skill.id,
                Skill.slug,
                Skill.name,
                Skill.description,
                Skill.layer,
                Skill.is_enabled,
                Skill.status,
                Skill.current_version_id,
                current.c.version.label("current_version"),
                func.coalesce(latest.c.latest, 0).label("latest_version"),
                func.coalesce(newest.c.scan_status, ScanStatus.PENDING.value).label("latest_scan_status"),
                Skill.created_at,
                Skill.updated_at,
            )
            .select_from(Skill)
            .outerjoin(current, current.c.id == Skill.current_version_id)
            .outerjoin(latest, latest.c.skill_id == Skill.id)
            .outerjoin(newest, (newest.c.skill_id == Skill.id) & (newest.c.version == latest.c.latest))
        )

    @staticmethod
    def _record(row: Any) -> UserSkillRecord:
        return UserSkillRecord(
            id=row.id,
            slug=row.slug,
            name=row.name,
            description=row.description,
            layer=row.layer,
            is_enabled=row.is_enabled,
            status=row.status,
            current_version_id=row.current_version_id,
            current_version=row.current_version,
            latest_version=row.latest_version,
            latest_scan_status=row.latest_scan_status,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def lock_skill(self, user_id: UUID, skill_id: UUID) -> UserSkillRecord | None:
        locked = await self._session.scalar(
            select(Skill.id).where(*owned_filters(user_id), Skill.id == skill_id).with_for_update()
        )
        if locked is None:
            return None
        return await self.record_of(user_id, skill_id)

    async def record_of(self, user_id: UUID, skill_id: UUID) -> UserSkillRecord | None:
        statement = self._records_statement().where(*owned_filters(user_id), Skill.id == skill_id)
        row = (await self._session.execute(statement)).first()
        return self._record(row) if row is not None else None

    async def page(self, user_id: UUID, layer: str | None, cursor: Cursor | None, limit: int) -> list[UserSkillRecord]:
        statement = self._records_statement().where(*owned_filters(user_id))
        if layer is not None:
            statement = statement.where(Skill.layer == layer)
        statement = keyset_page(statement, created_at=Skill.created_at, id_=Skill.id, cursor=cursor, limit=limit)
        return [self._record(row) for row in await self._session.execute(statement)]

    async def latest_number(self, skill_id: UUID) -> int:
        highest = await self._session.scalar(
            select(func.max(SkillVersion.version)).where(SkillVersion.skill_id == skill_id)
        )
        return highest or 0

    async def insert_version(self, row: NewUserVersion) -> UUID:
        version = SkillVersion(
            id=new_id(),
            skill_id=row.skill_id,
            version=row.number,
            body_md=row.body,
            frontmatter=row.frontmatter,
            checksum=row.checksum,
            scan_status=ScanStatus.PENDING.value,
            layer=row.layer,
            warnings=row.warnings,
            created_by=row.user_id,
        )
        self._session.add(version)
        await self._session.flush()
        return version.id

    async def insert_file(self, row: NewStoredFile) -> None:
        self._session.add(
            SkillFile(
                id=new_id(),
                skill_version_id=row.version_id,
                path=row.path,
                asset_id=row.asset_id,
                content_type=row.content_type,
                size_bytes=row.size_bytes,
                sha256=row.sha256,
            )
        )
        await self._session.flush()

    async def versions_of(self, user_id: UUID, skill_id: UUID) -> list[VersionRow]:
        statement = (
            select(SkillVersion)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(*owned_filters(user_id), Skill.id == skill_id)
            .order_by(SkillVersion.version.desc())
            .execution_options(populate_existing=True)
        )
        return [version_row(version) for version in await self._session.scalars(statement)]

    async def version_of(self, user_id: UUID, skill_id: UUID, number: int) -> VersionRow | None:
        statement = (
            select(SkillVersion)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(*owned_filters(user_id), Skill.id == skill_id, SkillVersion.version == number)
            .execution_options(populate_existing=True)
        )
        version = await self._session.scalar(statement)
        return version_row(version) if version is not None else None

    async def files_of(self, user_id: UUID, version_id: UUID) -> list[StoredFile]:
        statement = (
            select(SkillFile, Asset.storage_key)
            .join(Asset, Asset.id == SkillFile.asset_id)
            .join(SkillVersion, SkillVersion.id == SkillFile.skill_version_id)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(SkillFile.skill_version_id == version_id, *owned_filters(user_id))
            .order_by(SkillFile.path)
        )
        return [
            StoredFile(
                id=file.id,
                path=file.path,
                asset_id=file.asset_id,
                content_type=file.content_type,
                size_bytes=file.size_bytes,
                sha256=bytes(file.sha256),
                storage_key=key,
            )
            for file, key in await self._session.execute(statement)
        ]

    async def version_count(self, skill_id: UUID) -> int:
        statement = select(func.count()).select_from(SkillVersion).where(SkillVersion.skill_id == skill_id)
        return int(await self._session.scalar(statement) or 0)

    async def stored_bytes(self, user_id: UUID) -> int:
        owned = (Skill.owner_user_id == user_id, Skill.visibility == USER_VISIBILITY)
        bodies = (
            select(func.coalesce(func.sum(func.octet_length(SkillVersion.body_md)), 0))
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(*owned)
        )
        files = (
            select(func.coalesce(func.sum(SkillFile.size_bytes), 0))
            .join(SkillVersion, SkillVersion.id == SkillFile.skill_version_id)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(*owned)
        )
        return int(await self._session.scalar(bodies) or 0) + int(await self._session.scalar(files) or 0)

    async def prune_versions(self, user_id: UUID, skill_id: UUID, count: int) -> list[UUID]:
        job_skills = table("job_skills", column("skill_version_id"))
        in_use = exists().where(job_skills.c.skill_version_id == SkillVersion.id)
        statement = (
            select(SkillVersion.id)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(
                *owned_filters(user_id),
                Skill.id == skill_id,
                SkillVersion.scan_status != ScanStatus.PENDING.value,
                SkillVersion.id.is_distinct_from(Skill.current_version_id),
                ~in_use,
            )
            .order_by(SkillVersion.version)
            .limit(count)
        )
        version_ids = list(await self._session.scalars(statement))
        if not version_ids:
            return []
        asset_ids = list(
            await self._session.scalars(select(SkillFile.asset_id).where(SkillFile.skill_version_id.in_(version_ids)))
        )
        await self._session.execute(delete(SkillVersion).where(SkillVersion.id.in_(version_ids)))
        if asset_ids:
            await self._session.execute(delete(Asset).where(Asset.id.in_(asset_ids)))
        return version_ids

    async def scan_target(self, version_id: UUID) -> ScanTarget | None:
        statement = (
            select(SkillVersion, Skill.owner_user_id)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(SkillVersion.id == version_id, Skill.owner_user_id.is_not(None), Skill.deleted_at.is_(None))
        )
        row = (await self._session.execute(statement)).first()
        if row is None:
            return None
        version, owner = row
        return ScanTarget(
            version_id=version.id,
            skill_id=version.skill_id,
            user_id=cast("UUID", owner),
            version=version.version,
            scan_status=version.scan_status,
            name=str(version.frontmatter["name"]),
            description=str(version.frontmatter["description"]),
            body=version.body_md,
        )

    async def finish_scan(self, version_id: UUID, status: str, report: dict[str, Any], scanned_at: datetime) -> bool:
        statement = (
            update(SkillVersion)
            .where(SkillVersion.id == version_id, SkillVersion.scan_status == ScanStatus.PENDING.value)
            .values(scan_status=status, scan_report=report, scanned_at=scanned_at)
            .returning(SkillVersion.id)
        )
        return await self._session.scalar(statement) is not None

    async def activate(self, version_id: UUID) -> bool:
        version = await self._session.get(SkillVersion, version_id, populate_existing=True)
        if version is None or version.scan_status != ScanStatus.PASSED.value:
            return False
        skill = await self._session.scalar(
            select(Skill)
            .where(Skill.id == version.skill_id, Skill.deleted_at.is_(None))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if skill is None:
            return False
        current = (
            await self._session.get(SkillVersion, skill.current_version_id, populate_existing=True)
            if skill.current_version_id is not None
            else None
        )
        if current is not None and not self._supersedes(version, current):
            return False
        await self._point(skill, version)
        return True

    @staticmethod
    def _supersedes(version: SkillVersion, current: SkillVersion) -> bool:
        reference = current.activated_at or current.created_at
        return version.version > current.version and version.created_at >= reference

    async def _point(self, skill: Skill, version: SkillVersion) -> None:
        await self._session.execute(
            update(SkillVersion).where(SkillVersion.id == version.id).values(activated_at=func.now())
        )
        skill.current_version_id = version.id
        skill.name = str(version.frontmatter["name"])
        skill.description = str(version.frontmatter["description"])
        skill.layer = version.layer
        skill.status = ACTIVE_STATUS
        await self._session.flush()

    async def roll_back(self, user_id: UUID, skill_id: UUID, number: int) -> bool:
        skill = await self._session.scalar(
            select(Skill)
            .where(*owned_filters(user_id), Skill.id == skill_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if skill is None:
            return False
        version = await self._session.scalar(
            select(SkillVersion).where(
                SkillVersion.skill_id == skill_id,
                SkillVersion.version == number,
                SkillVersion.scan_status == ScanStatus.PASSED.value,
            )
        )
        if version is None:
            return False
        await self._point(skill, version)
        return True

    async def set_enabled(self, user_id: UUID, skill_id: UUID, enabled: bool) -> None:
        await self._session.execute(
            update(Skill).where(*owned_filters(user_id), Skill.id == skill_id).values(is_enabled=enabled)
        )

    async def soft_delete(self, user_id: UUID, skill_id: UUID, now: datetime) -> None:
        await self._session.execute(
            update(Skill).where(*owned_filters(user_id), Skill.id == skill_id).values(deleted_at=now, is_enabled=False)
        )

    async def upsert_embedding(self, version_id: UUID, vector: Sequence[float], model: str) -> None:
        statement = pg_insert(SkillEmbedding).values(skill_version_id=version_id, embedding=list(vector), model=model)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=[SkillEmbedding.skill_version_id],
                set_={
                    "embedding": statement.excluded.embedding,
                    "model": statement.excluded.model,
                    "updated_at": func.now(),
                },
            )
        )

    async def has_embedding(self, version_id: UUID) -> bool:
        statement = select(SkillEmbedding.skill_version_id).where(SkillEmbedding.skill_version_id == version_id)
        return await self._session.scalar(statement) is not None

    async def pending_versions(self, older_than: datetime, newer_than: datetime, limit: int) -> list[UUID]:
        statement = (
            select(SkillVersion.id)
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(
                SkillVersion.scan_status == ScanStatus.PENDING.value,
                SkillVersion.created_at < older_than,
                SkillVersion.created_at > newer_than,
                Skill.deleted_at.is_(None),
            )
            .order_by(SkillVersion.created_at)
            .limit(limit)
        )
        return list(await self._session.scalars(statement))

    async def flagged_page(self, cursor: Cursor | None, limit: int) -> list[FlaggedRow]:
        statement = (
            select(
                SkillVersion.id,
                SkillVersion.skill_id,
                Skill.owner_user_id,
                Skill.slug,
                SkillVersion.version,
                SkillVersion.layer,
                SkillVersion.created_at,
                SkillVersion.scanned_at,
                SkillVersion.scan_report,
                SkillVersion.body_md,
            )
            .join(Skill, Skill.id == SkillVersion.skill_id)
            .where(
                SkillVersion.scan_status == ScanStatus.FLAGGED.value,
                Skill.visibility == USER_VISIBILITY,
                Skill.deleted_at.is_(None),
            )
        )
        statement = keyset_page(
            statement, created_at=SkillVersion.created_at, id_=SkillVersion.id, cursor=cursor, limit=limit
        )
        return [
            FlaggedRow(
                version_id=row.id,
                skill_id=row.skill_id,
                owner_user_id=row.owner_user_id,
                slug=row.slug,
                version=row.version,
                layer=row.layer,
                created_at=row.created_at,
                scanned_at=row.scanned_at,
                report=dict(row.scan_report) if row.scan_report is not None else None,
                body=row.body_md,
            )
            for row in await self._session.execute(statement)
        ]

    async def override(self, version_id: UUID, admin_id: UUID, reason: str) -> bool:
        statement = (
            update(SkillVersion)
            .where(SkillVersion.id == version_id, SkillVersion.scan_status == ScanStatus.FLAGGED.value)
            .values(scan_status=ScanStatus.PASSED.value, override_reason=reason, overridden_by=admin_id)
            .returning(SkillVersion.id)
        )
        return await self._session.scalar(statement) is not None

    def _candidate_statement(self, user_id: UUID, *extra: ColumnElement[Any]) -> Select[*tuple[Any, ...]]:
        return (
            select(
                Skill.id.label("skill_id"),
                Skill.slug,
                Skill.name,
                Skill.description,
                SkillVersion.layer,
                SkillVersion.id.label("version_id"),
                func.char_length(SkillVersion.body_md).label("body_length"),
                *extra,
            )
            .select_from(Skill)
            .join(SkillVersion, SkillVersion.id == Skill.current_version_id)
            .where(*usable_filters(user_id))
        )

    async def nearest(self, user_id: UUID, layer: str, embedding: Sequence[float], limit: int) -> list[CandidateRow]:
        distance = cast(
            "ColumnElement[float]", SkillEmbedding.embedding.op(COSINE_DISTANCE, return_type=Float)(list(embedding))
        )
        statement = (
            self._candidate_statement(user_id, distance.label("distance"))
            .join(SkillEmbedding, SkillEmbedding.skill_version_id == SkillVersion.id)
            .where(SkillVersion.layer == layer)
            .order_by(distance, Skill.slug)
            .limit(limit)
        )
        return [candidate(row, 1.0 - float(row.distance)) for row in await self._session.execute(statement)]

    async def by_ids(self, user_id: UUID, ids: Sequence[UUID]) -> list[CandidateRow]:
        if not ids:
            return []
        statement = self._candidate_statement(user_id).where(Skill.id.in_(list(ids))).order_by(Skill.slug)
        return [candidate(row, None) for row in await self._session.execute(statement)]

    async def loadable(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadRow]:
        if not version_ids:
            return []
        tokens = func.jsonb_extract_path_text(SkillVersion.frontmatter, "metadata", "tokens")
        statement = (
            self._candidate_statement(user_id, SkillVersion.body_md.label("body"), tokens.label("tokens"))
            .where(SkillVersion.id.in_(list(version_ids)))
            .order_by(Skill.slug)
        )
        return [
            LoadRow(candidate=candidate(row, None), body=row.body, tokens=row.tokens or "")
            for row in await self._session.execute(statement)
        ]

    async def pin_rows(self, user_id: UUID, ids: Sequence[UUID]) -> list[PinRow]:
        if not ids:
            return []
        file_chars = (
            select(func.coalesce(func.sum(SkillFile.size_bytes), 0))
            .where(SkillFile.skill_version_id == SkillVersion.id, SkillFile.content_type.in_(PROMPT_CONTENT_TYPES))
            .correlate(SkillVersion)
            .scalar_subquery()
        )
        owned = (
            select(
                Skill.id,
                Skill.slug,
                Skill.layer,
                Skill.is_enabled,
                SkillVersion.id.label("version_id"),
                SkillVersion.scan_status,
                func.coalesce(func.char_length(SkillVersion.body_md), 0).label("body_length"),
                file_chars.label("file_chars"),
            )
            .select_from(Skill)
            .outerjoin(SkillVersion, SkillVersion.id == Skill.current_version_id)
            .where(*owned_filters(user_id), Skill.id.in_(list(ids)))
        )
        system = (
            select(
                Skill.id,
                Skill.slug,
                Skill.layer,
                Skill.is_enabled,
                SkillVersion.id.label("version_id"),
                SkillVersion.scan_status,
                func.char_length(SkillVersion.body_md).label("body_length"),
            )
            .select_from(Skill)
            .join(SkillVersion, SkillVersion.id == Skill.current_version_id)
            .where(
                Skill.visibility == "system",
                Skill.owner_user_id.is_(None),
                Skill.deleted_at.is_(None),
                Skill.status == ACTIVE_STATUS,
                Skill.id.in_(list(ids)),
            )
        )
        rows = [
            PinRow(
                row.id,
                row.slug,
                row.layer,
                row.is_enabled,
                row.version_id,
                row.scan_status,
                row.body_length,
                int(row.file_chars),
                False,
            )
            for row in await self._session.execute(owned)
        ]
        rows.extend(
            PinRow(
                row.id, row.slug, row.layer, row.is_enabled, row.version_id, row.scan_status, row.body_length, 0, True
            )
            for row in await self._session.execute(system)
        )
        return rows

    async def export_rows(self, user_id: UUID) -> list[tuple[UserSkillRecord, list[VersionRow]]]:
        records = [
            self._record(row)
            for row in await self._session.execute(
                self._records_statement().where(*owned_filters(user_id)).order_by(Skill.created_at, Skill.id)
            )
        ]
        return [(record, await self.versions_of(user_id, record.id)) for record in records]

    async def system_summaries(self, layer: str | None) -> list[SystemSkillView]:
        statement = (
            select(Skill.id, Skill.slug, Skill.name, Skill.description, Skill.layer)
            .where(
                Skill.visibility == "system",
                Skill.owner_user_id.is_(None),
                Skill.deleted_at.is_(None),
                Skill.status == ACTIVE_STATUS,
                Skill.is_enabled.is_(True),
            )
            .order_by(Skill.layer, Skill.slug)
        )
        if layer is not None:
            statement = statement.where(Skill.layer == layer)
        return [
            SystemSkillView(
                id=row.id, slug=row.slug, name=row.name, description=row.description, layer=SkillLayer(row.layer)
            )
            for row in await self._session.execute(statement)
        ]

    async def purgeable(self, deleted_before: datetime, limit: int) -> list[PurgeTarget]:
        job_skills = table("job_skills", column("skill_version_id"))
        used = (
            select(SkillVersion.skill_id)
            .join(job_skills, job_skills.c.skill_version_id == SkillVersion.id)
            .scalar_subquery()
        )
        statement = (
            select(Skill.id, Skill.owner_user_id)
            .where(
                Skill.visibility == USER_VISIBILITY,
                Skill.owner_user_id.is_not(None),
                Skill.deleted_at < deleted_before,
                Skill.id.not_in(used),
            )
            .order_by(Skill.deleted_at)
            .limit(limit)
        )
        targets: list[PurgeTarget] = []
        for skill_id, owner in (await self._session.execute(statement)).all():
            versions = await self._session.scalars(select(SkillVersion.id).where(SkillVersion.skill_id == skill_id))
            targets.append(PurgeTarget(skill_id, cast("UUID", owner), tuple(versions)))
        return targets

    async def hard_delete(self, skill_id: UUID) -> None:
        assets = select(SkillFile.asset_id).join(SkillVersion, SkillVersion.id == SkillFile.skill_version_id)
        asset_ids = list(await self._session.scalars(assets.where(SkillVersion.skill_id == skill_id)))
        await self._session.execute(delete(Skill).where(Skill.id == skill_id, Skill.visibility == USER_VISIBILITY))
        if asset_ids:
            await self._session.execute(delete(Asset).where(Asset.id.in_(asset_ids)))
