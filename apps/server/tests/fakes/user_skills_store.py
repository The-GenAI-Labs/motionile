from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.storage import InMemoryStorage

from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.engine.ai.ports import SkillLayer
from motionile.modules.media import AssetKind, AssetSpec, AssetStatus, AssetView
from motionile.modules.skills.user_domain import PROMPT_CONTENT_TYPES, ScanStatus
from motionile.modules.skills.user_repository import (
    CandidateRow,
    FlaggedRow,
    LoadRow,
    NewStoredFile,
    NewUserSkill,
    NewUserVersion,
    PinRow,
    PurgeTarget,
    ScanTarget,
    StoredFile,
    UserSkillRecord,
    VersionRow,
)
from motionile.modules.skills.user_schemas import SystemSkillView

EPOCH = datetime(2026, 10, 31, 12, 0, tzinfo=UTC)


def cosine(first: Sequence[float], second: Sequence[float]) -> float:
    return sum(left * right for left, right in zip(first, second, strict=True))


@dataclass
class WorldSkill:
    id: UUID
    user_id: UUID
    slug: str
    name: str
    description: str
    layer: str
    created_at: datetime
    updated_at: datetime
    is_enabled: bool = True
    status: str = "draft"
    current_version_id: UUID | None = None
    deleted_at: datetime | None = None


@dataclass
class WorldVersion:
    id: UUID
    skill_id: UUID
    number: int
    body: str
    frontmatter: dict[str, Any]
    checksum: bytes
    layer: str
    warnings: list[dict[str, str]]
    created_at: datetime
    scan_status: str = "pending"
    scan_report: dict[str, Any] | None = None
    scanned_at: datetime | None = None
    activated_at: datetime | None = None
    override_reason: str | None = None
    overridden_by: UUID | None = None


@dataclass
class WorldFile:
    version_id: UUID
    path: str
    asset_id: UUID
    content_type: str
    size_bytes: int
    sha256: bytes


@dataclass
class UserSkillWorld:
    skills: dict[UUID, WorldSkill] = field(default_factory=dict[UUID, WorldSkill])
    versions: dict[UUID, WorldVersion] = field(default_factory=dict[UUID, WorldVersion])
    files: list[WorldFile] = field(default_factory=list[WorldFile])
    embeddings: dict[UUID, tuple[list[float], str]] = field(default_factory=dict[UUID, tuple[list[float], str]])
    asset_keys: dict[UUID, str] = field(default_factory=dict[UUID, str])
    used_by_jobs: set[UUID] = field(default_factory=set[UUID])
    versions_used_by_jobs: set[UUID] = field(default_factory=set[UUID])
    system_pins: list[PinRow] = field(default_factory=list[PinRow])
    system_views: list[SystemSkillView] = field(default_factory=list[SystemSkillView])
    storage: InMemoryStorage = field(default_factory=InMemoryStorage)
    transactions: int = 0
    tick: int = 0

    def next_time(self) -> datetime:
        self.tick += 1
        return EPOCH + timedelta(seconds=self.tick)

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        self.transactions += 1
        yield AsyncSession()

    def store(self, session: AsyncSession) -> "InMemoryUserSkillStore":
        del session
        return InMemoryUserSkillStore(self)

    def live(self, user_id: UUID) -> list[WorldSkill]:
        return [skill for skill in self.skills.values() if skill.user_id == user_id and skill.deleted_at is None]

    def versions_of(self, skill_id: UUID) -> list[WorldVersion]:
        return sorted((v for v in self.versions.values() if v.skill_id == skill_id), key=lambda v: v.number)

    def by_slug(self, user_id: UUID, slug: str) -> WorldSkill | None:
        return next((skill for skill in self.live(user_id) if skill.slug == slug), None)

    def current(self, skill: WorldSkill) -> WorldVersion | None:
        return self.versions.get(skill.current_version_id) if skill.current_version_id is not None else None


@dataclass
class FakeAssets:
    world: UserSkillWorld
    stored: list[AssetSpec] = field(default_factory=list[AssetSpec])

    async def store_bytes(self, session: AsyncSession, data: bytes, spec: AssetSpec) -> AssetView:
        del session

        async def one() -> AsyncGenerator[bytes]:
            yield data

        await self.world.storage.put(spec.key, one(), content_type=spec.content_type)
        self.stored.append(spec)
        asset_id = new_id()
        self.world.asset_keys[asset_id] = spec.key
        return AssetView(
            id=asset_id,
            owner_user_id=spec.owner_user_id,
            kind=AssetKind.SKILL_FILE,
            storage_key=spec.key,
            content_type=spec.content_type,
            size_bytes=len(data),
            sha256=None,
            duration_ms=None,
            width=None,
            height=None,
            status=AssetStatus.READY,
            metadata={},
            created_at=EPOCH,
        )


class InMemoryUserSkillStore:
    def __init__(self, world: UserSkillWorld) -> None:
        self._world = world

    async def lock_user(self, user_id: UUID) -> None:
        del user_id

    async def count_skills(self, user_id: UUID) -> int:
        return len(self._world.live(user_id))

    async def slug_taken(self, user_id: UUID, slug: str) -> bool:
        return self._world.by_slug(user_id, slug) is not None

    async def insert_skill(self, row: NewUserSkill) -> UUID:
        now = self._world.next_time()
        skill = WorldSkill(new_id(), row.user_id, row.slug, row.name, row.description, row.layer, now, now)
        self._world.skills[skill.id] = skill
        return skill.id

    def _record(self, skill: WorldSkill) -> UserSkillRecord:
        versions = self._world.versions_of(skill.id)
        current = self._world.current(skill)
        newest = versions[-1] if versions else None
        return UserSkillRecord(
            id=skill.id,
            slug=skill.slug,
            name=skill.name,
            description=skill.description,
            layer=skill.layer,
            is_enabled=skill.is_enabled,
            status=skill.status,
            current_version_id=skill.current_version_id,
            current_version=current.number if current is not None else None,
            latest_version=newest.number if newest is not None else 0,
            latest_scan_status=newest.scan_status if newest is not None else "pending",
            created_at=skill.created_at,
            updated_at=skill.updated_at,
        )

    def _owned(self, user_id: UUID, skill_id: UUID) -> WorldSkill | None:
        skill = self._world.skills.get(skill_id)
        return skill if skill is not None and skill.user_id == user_id and skill.deleted_at is None else None

    async def lock_skill(self, user_id: UUID, skill_id: UUID) -> UserSkillRecord | None:
        return await self.record_of(user_id, skill_id)

    async def record_of(self, user_id: UUID, skill_id: UUID) -> UserSkillRecord | None:
        skill = self._owned(user_id, skill_id)
        return self._record(skill) if skill is not None else None

    async def page(self, user_id: UUID, layer: str | None, cursor: Cursor | None, limit: int) -> list[UserSkillRecord]:
        records = [self._record(skill) for skill in self._world.live(user_id) if layer is None or skill.layer == layer]
        records.sort(key=lambda record: (record.created_at, record.id), reverse=True)
        if cursor is not None:
            records = [item for item in records if (item.created_at, item.id) < (cursor.created_at, cursor.id)]
        return records[: limit + 1]

    async def latest_number(self, skill_id: UUID) -> int:
        return max((v.number for v in self._world.versions_of(skill_id)), default=0)

    async def insert_version(self, row: NewUserVersion) -> UUID:
        version = WorldVersion(
            new_id(),
            row.skill_id,
            row.number,
            row.body,
            row.frontmatter,
            row.checksum,
            row.layer,
            list(row.warnings),
            self._world.next_time(),
        )
        self._world.versions[version.id] = version
        return version.id

    async def insert_file(self, row: NewStoredFile) -> None:
        self._world.files.append(
            WorldFile(row.version_id, row.path, row.asset_id, row.content_type, row.size_bytes, row.sha256)
        )

    @staticmethod
    def _row(version: WorldVersion) -> VersionRow:
        return VersionRow(
            id=version.id,
            skill_id=version.skill_id,
            version=version.number,
            scan_status=version.scan_status,
            layer=version.layer,
            checksum=version.checksum,
            body=version.body,
            frontmatter=version.frontmatter,
            scan_report=version.scan_report,
            warnings=[dict(item) for item in version.warnings],
            override_reason=version.override_reason,
            created_at=version.created_at,
            scanned_at=version.scanned_at,
            activated_at=version.activated_at,
        )

    async def versions_of(self, user_id: UUID, skill_id: UUID) -> list[VersionRow]:
        if self._owned(user_id, skill_id) is None:
            return []
        return [self._row(version) for version in reversed(self._world.versions_of(skill_id))]

    async def version_of(self, user_id: UUID, skill_id: UUID, number: int) -> VersionRow | None:
        if self._owned(user_id, skill_id) is None:
            return None
        found = next((v for v in self._world.versions_of(skill_id) if v.number == number), None)
        return self._row(found) if found is not None else None

    async def files_of(self, user_id: UUID, version_id: UUID) -> list[StoredFile]:
        version = self._world.versions.get(version_id)
        if version is None or self._owned(user_id, version.skill_id) is None:
            return []
        return [
            StoredFile(
                id=new_id(),
                path=item.path,
                asset_id=item.asset_id,
                content_type=item.content_type,
                size_bytes=item.size_bytes,
                sha256=item.sha256,
                storage_key=self._world.asset_keys[item.asset_id],
            )
            for item in sorted(self._world.files, key=lambda item: item.path)
            if item.version_id == version_id
        ]

    async def version_count(self, skill_id: UUID) -> int:
        return len(self._world.versions_of(skill_id))

    async def stored_bytes(self, user_id: UUID) -> int:
        owned = {skill.id for skill in self._world.skills.values() if skill.user_id == user_id}
        versions = {version.id: version for version in self._world.versions.values() if version.skill_id in owned}
        bodies = sum(len(version.body.encode()) for version in versions.values())
        return bodies + sum(item.size_bytes for item in self._world.files if item.version_id in versions)

    async def prune_versions(self, user_id: UUID, skill_id: UUID, count: int) -> list[UUID]:
        skill = self._owned(user_id, skill_id)
        if skill is None:
            return []
        removable = [
            version
            for version in self._world.versions_of(skill_id)
            if version.scan_status != ScanStatus.PENDING.value
            and version.id != skill.current_version_id
            and version.id not in self._world.versions_used_by_jobs
        ][:count]
        for version in removable:
            for item in [item for item in self._world.files if item.version_id == version.id]:
                self._world.files.remove(item)
            del self._world.versions[version.id]
            self._world.embeddings.pop(version.id, None)
        return [version.id for version in removable]

    async def scan_target(self, version_id: UUID) -> ScanTarget | None:
        version = self._world.versions.get(version_id)
        if version is None:
            return None
        skill = self._world.skills[version.skill_id]
        if skill.deleted_at is not None:
            return None
        return ScanTarget(
            version_id=version.id,
            skill_id=skill.id,
            user_id=skill.user_id,
            version=version.number,
            scan_status=version.scan_status,
            name=str(version.frontmatter["name"]),
            description=str(version.frontmatter["description"]),
            body=version.body,
        )

    async def finish_scan(self, version_id: UUID, status: str, report: dict[str, Any], scanned_at: datetime) -> bool:
        version = self._world.versions[version_id]
        if version.scan_status != ScanStatus.PENDING.value:
            return False
        version.scan_status = status
        version.scan_report = report
        version.scanned_at = scanned_at
        return True

    def _point(self, skill: WorldSkill, version: WorldVersion) -> None:
        version.activated_at = self._world.next_time()
        skill.current_version_id = version.id
        skill.name = str(version.frontmatter["name"])
        skill.description = str(version.frontmatter["description"])
        skill.layer = version.layer
        skill.status = "active"
        skill.updated_at = self._world.next_time()

    async def activate(self, version_id: UUID) -> bool:
        version = self._world.versions.get(version_id)
        if version is None or version.scan_status != ScanStatus.PASSED.value:
            return False
        skill = self._world.skills[version.skill_id]
        if skill.deleted_at is not None:
            return False
        current = self._world.current(skill)
        if current is not None:
            reference = current.activated_at or current.created_at
            if version.number <= current.number or version.created_at < reference:
                return False
        self._point(skill, version)
        return True

    async def roll_back(self, user_id: UUID, skill_id: UUID, number: int) -> bool:
        skill = self._owned(user_id, skill_id)
        if skill is None:
            return False
        version = next(
            (v for v in self._world.versions_of(skill_id) if v.number == number and v.scan_status == "passed"), None
        )
        if version is None:
            return False
        self._point(skill, version)
        return True

    async def set_enabled(self, user_id: UUID, skill_id: UUID, enabled: bool) -> None:
        skill = self._owned(user_id, skill_id)
        if skill is not None:
            skill.is_enabled = enabled

    async def soft_delete(self, user_id: UUID, skill_id: UUID, now: datetime) -> None:
        skill = self._owned(user_id, skill_id)
        if skill is not None:
            skill.deleted_at = now
            skill.is_enabled = False

    async def upsert_embedding(self, version_id: UUID, vector: Sequence[float], model: str) -> None:
        self._world.embeddings[version_id] = (list(vector), model)

    async def has_embedding(self, version_id: UUID) -> bool:
        return version_id in self._world.embeddings

    async def pending_versions(self, older_than: datetime, newer_than: datetime, limit: int) -> list[UUID]:
        found = [
            version
            for version in self._world.versions.values()
            if version.scan_status == "pending" and newer_than < version.created_at < older_than
        ]
        return [version.id for version in sorted(found, key=lambda version: version.created_at)[:limit]]

    async def flagged_page(self, cursor: Cursor | None, limit: int) -> list[FlaggedRow]:
        rows = [
            FlaggedRow(
                version_id=version.id,
                skill_id=version.skill_id,
                owner_user_id=self._world.skills[version.skill_id].user_id,
                slug=self._world.skills[version.skill_id].slug,
                version=version.number,
                layer=version.layer,
                created_at=version.created_at,
                scanned_at=version.scanned_at,
                report=version.scan_report,
                body=version.body,
            )
            for version in self._world.versions.values()
            if version.scan_status == "flagged" and self._world.skills[version.skill_id].deleted_at is None
        ]
        rows.sort(key=lambda row: (row.created_at, row.version_id), reverse=True)
        if cursor is not None:
            rows = [row for row in rows if (row.created_at, row.version_id) < (cursor.created_at, cursor.id)]
        return rows[: limit + 1]

    async def override(self, version_id: UUID, admin_id: UUID, reason: str) -> bool:
        version = self._world.versions.get(version_id)
        if version is None or version.scan_status != ScanStatus.FLAGGED.value:
            return False
        version.scan_status = ScanStatus.PASSED.value
        version.override_reason = reason
        version.overridden_by = admin_id
        return True

    def _usable(self, user_id: UUID) -> list[tuple[WorldSkill, WorldVersion]]:
        pairs = [(skill, self._world.current(skill)) for skill in self._world.live(user_id)]
        return [
            (skill, version)
            for skill, version in pairs
            if version is not None and skill.is_enabled and skill.status == "active" and version.scan_status == "passed"
        ]

    @staticmethod
    def _candidate(skill: WorldSkill, version: WorldVersion, similarity: float | None) -> CandidateRow:
        return CandidateRow(
            skill_id=skill.id,
            slug=skill.slug,
            name=skill.name,
            description=skill.description,
            layer=version.layer,
            version_id=version.id,
            body_length=len(version.body),
            similarity=similarity,
        )

    async def nearest(self, user_id: UUID, layer: str, embedding: Sequence[float], limit: int) -> list[CandidateRow]:
        scored = [
            (cosine(self._world.embeddings[version.id][0], embedding), skill, version)
            for skill, version in self._usable(user_id)
            if version.layer == layer and version.id in self._world.embeddings
        ]
        scored.sort(key=lambda item: (-item[0], item[1].slug))
        return [self._candidate(skill, version, score) for score, skill, version in scored[:limit]]

    async def by_ids(self, user_id: UUID, ids: Sequence[UUID]) -> list[CandidateRow]:
        wanted = set(ids)
        return [
            self._candidate(skill, version, None)
            for skill, version in sorted(self._usable(user_id), key=lambda pair: pair[0].slug)
            if skill.id in wanted
        ]

    async def loadable(self, user_id: UUID, version_ids: Sequence[UUID]) -> list[LoadRow]:
        wanted = set(version_ids)
        return [
            LoadRow(
                candidate=self._candidate(skill, version, None),
                body=version.body,
                tokens=str(version.frontmatter.get("metadata", {}).get("tokens", "")),
            )
            for skill, version in sorted(self._usable(user_id), key=lambda pair: pair[0].slug)
            if version.id in wanted
        ]

    async def pin_rows(self, user_id: UUID, ids: Sequence[UUID]) -> list[PinRow]:
        wanted = set(ids)
        rows: list[PinRow] = []
        for skill in self._world.live(user_id):
            if skill.id not in wanted:
                continue
            version = self._world.current(skill)
            file_chars = sum(
                item.size_bytes
                for item in self._world.files
                if version is not None and item.version_id == version.id and item.content_type in PROMPT_CONTENT_TYPES
            )
            rows.append(
                PinRow(
                    skill.id,
                    skill.slug,
                    skill.layer,
                    skill.is_enabled,
                    version.id if version is not None else None,
                    version.scan_status if version is not None else None,
                    len(version.body) if version is not None else 0,
                    file_chars,
                    False,
                )
            )
        rows.extend(row for row in self._world.system_pins if row.skill_id in wanted)
        return rows

    async def export_rows(self, user_id: UUID) -> list[tuple[UserSkillRecord, list[VersionRow]]]:
        return [
            (self._record(skill), [self._row(v) for v in reversed(self._world.versions_of(skill.id))])
            for skill in sorted(self._world.live(user_id), key=lambda skill: skill.created_at)
        ]

    async def system_summaries(self, layer: str | None) -> list[SystemSkillView]:
        return [view for view in self._world.system_views if layer is None or view.layer == SkillLayer(layer)]

    async def purgeable(self, deleted_before: datetime, limit: int) -> list[PurgeTarget]:
        found = [
            skill
            for skill in self._world.skills.values()
            if skill.deleted_at is not None
            and skill.deleted_at < deleted_before
            and skill.id not in self._world.used_by_jobs
        ]
        return [
            PurgeTarget(skill.id, skill.user_id, tuple(version.id for version in self._world.versions_of(skill.id)))
            for skill in found[:limit]
        ]

    async def hard_delete(self, skill_id: UUID) -> None:
        version_ids = {version.id for version in self._world.versions_of(skill_id)}
        self._world.files[:] = [item for item in self._world.files if item.version_id not in version_ids]
        for version_id in version_ids:
            del self._world.versions[version_id]
            self._world.embeddings.pop(version_id, None)
        del self._world.skills[skill_id]
