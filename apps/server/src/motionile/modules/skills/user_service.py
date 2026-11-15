from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from functools import partial
from typing import Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.pagination import Cursor
from motionile.core.storage.base import Storage
from motionile.engine.ai.ports import SkillLayer
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.audit import record as record_audit
from motionile.modules.media import AssetKind, AssetSpec, AssetView, skill_file_key, skill_version_prefix
from motionile.modules.skills.domain import AUDIT_TARGET, SkillAction
from motionile.modules.skills.exceptions import (
    SkillInvalidError,
    SkillLimitReachedError,
    SkillNameImmutableError,
    SkillNotFoundError,
    SkillNotReadyError,
    SkillSlugTakenError,
    SkillStorageLimitReachedError,
    SkillVersionLimitReachedError,
    SkillVersionNotFoundError,
    SkillVersionNotPassedError,
)
from motionile.modules.skills.packager import ArchiveContents, ArchiveInspector, build_archive
from motionile.modules.skills.runtime import SkillSettings
from motionile.modules.skills.sanitize import inspect_outcome
from motionile.modules.skills.screening import SkillUploadScreen
from motionile.modules.skills.user_domain import ScanStatus
from motionile.modules.skills.user_repository import (
    NewStoredFile,
    NewUserSkill,
    NewUserVersion,
    StoredFile,
    Transaction,
    UserSkillRecord,
    UserSkillStore,
    UserStoreFactory,
)
from motionile.modules.skills.user_schemas import (
    ImportResultView,
    SkillDraft,
    SystemSkillView,
    UserSkillDetailView,
    UserSkillVersionDetailView,
    UserSkillVersionView,
    ValidationReportView,
)
from motionile.modules.skills.user_views import finding_view, skill_detail, version_detail, version_view
from motionile.modules.skills.validation_gate import VALIDATION_GATE, ValidationGate
from motionile.modules.skills.validator import (
    Fields,
    Finding,
    ParsedSkill,
    SkillFileData,
    ValidationOutcome,
    compose_skill_md,
    render_skill_md,
    validate_skill,
)

logger = structlog.get_logger(__name__)

type EnqueueScan = Callable[[AsyncSession, UUID], None]


class SkillAssets(Protocol):
    async def store_bytes(self, session: AsyncSession, data: bytes, spec: AssetSpec) -> AssetView: ...


@dataclass(frozen=True, slots=True)
class UserSkillDeps:
    transaction: Transaction
    store_factory: UserStoreFactory
    assets: SkillAssets
    storage: Storage
    clock: Clock
    settings: SkillSettings
    enqueue_scan: EnqueueScan
    screen: SkillUploadScreen
    archives: ArchiveInspector
    gate: ValidationGate = VALIDATION_GATE


@dataclass(frozen=True, slots=True)
class VersionTarget:
    user_id: UUID
    skill_id: UUID
    number: int


@dataclass(frozen=True, slots=True)
class UserListing:
    items: list[UserSkillRecord]
    next_cursor: Cursor | None
    system: list[SystemSkillView]


@dataclass(frozen=True, slots=True)
class ExportedSkill:
    filename: str
    data: bytes


def draft_fields(draft: SkillDraft) -> Fields:
    return Fields(draft.name, draft.description, draft.layer, draft.license, draft.tokens, draft.format_base)


def outcome_of_draft(draft: SkillDraft, kept: Sequence[SkillFileData]) -> ValidationOutcome:
    skill_md = compose_skill_md(draft_fields(draft), draft.body).encode("utf-8")
    files = [SkillFileData(item.path, item.content.encode("utf-8")) for item in draft.files]
    return inspect_outcome(validate_skill(skill_md, [*files, *kept]))


def outcome_of_archive(contents: ArchiveContents) -> ValidationOutcome:
    if contents.errors or contents.skill_md is None:
        return ValidationOutcome(contents.errors, contents.warnings)
    outcome = inspect_outcome(validate_skill(contents.skill_md, contents.files))
    return ValidationOutcome(outcome.errors, (*contents.warnings, *outcome.warnings), outcome.skill)


def report_of(outcome: ValidationOutcome) -> ValidationReportView:
    skill = outcome.skill
    return ValidationReportView(
        valid=outcome.ok,
        errors=[finding_view(item) for item in outcome.errors],
        warnings=[finding_view(item) for item in outcome.warnings],
        name=skill.name if skill is not None else None,
        layer=skill.layer if skill is not None else None,
        file_count=len(skill.files) if skill is not None else 0,
    )


def require_valid(outcome: ValidationOutcome) -> ParsedSkill:
    if outcome.skill is None or outcome.errors:
        raise SkillInvalidError(outcome.errors, outcome.warnings)
    return replace(outcome.skill, warnings=outcome.warnings)


class UserSkillsService:
    def __init__(self, deps: UserSkillDeps) -> None:
        self._deps = deps

    async def list_skills(
        self, user_id: UUID, layer: SkillLayer | None, cursor: Cursor | None, limit: int
    ) -> UserListing:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            rows = await store.page(user_id, layer.value if layer is not None else None, cursor, limit)
            system = await store.system_summaries(layer.value if layer is not None else None) if cursor is None else []
        shown = rows[:limit]
        next_cursor = Cursor(shown[-1].created_at, shown[-1].id) if len(rows) > limit and shown else None
        return UserListing(shown, next_cursor, system)

    async def get(self, user_id: UUID, skill_id: UUID) -> UserSkillDetailView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            record = await store.record_of(user_id, skill_id)
            if record is None:
                raise SkillNotFoundError
            versions = await store.versions_of(user_id, skill_id)
        return skill_detail(record, versions)

    async def versions(self, user_id: UUID, skill_id: UUID) -> list[UserSkillVersionView]:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            record = await store.record_of(user_id, skill_id)
            if record is None:
                raise SkillNotFoundError
            rows = await store.versions_of(user_id, skill_id)
        return [version_view(row, record.current_version_id) for row in rows]

    async def version(self, user_id: UUID, skill_id: UUID, number: int) -> UserSkillVersionDetailView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            record = await store.record_of(user_id, skill_id)
            if record is None:
                raise SkillNotFoundError
            row = await store.version_of(user_id, skill_id, number)
            if row is None:
                raise SkillVersionNotFoundError
            files = await store.files_of(user_id, row.id)
        return version_detail(row, record.current_version_id, files)

    async def _archive_outcome(self, data: bytes) -> ValidationOutcome:
        contents = await self._deps.gate.limit(partial(self._deps.archives.inspect, data))
        return await self._deps.gate.run(partial(outcome_of_archive, contents))

    async def validate_draft(self, draft: SkillDraft) -> ValidationReportView:
        return report_of(await self._deps.gate.run(partial(outcome_of_draft, draft, ())))

    async def validate_archive(self, user_id: UUID, data: bytes) -> ValidationReportView:
        await self._deps.screen.screen_archive(user_id, data)
        return report_of(await self._archive_outcome(data))

    async def create(self, user_id: UUID, draft: SkillDraft, context: AuditContext) -> UserSkillDetailView:
        if draft.keep_files:
            raise SkillInvalidError((Finding("keep_files_unavailable", "A new skill has no earlier files to keep."),))
        parsed = require_valid(await self._deps.gate.run(partial(outcome_of_draft, draft, ())))
        await self._deps.screen.screen_images(user_id, parsed.files)
        return await self._insert(user_id, parsed, SkillAction.USER_CREATED, context)

    async def import_archive(self, user_id: UUID, data: bytes, context: AuditContext) -> ImportResultView:
        await self._deps.screen.screen_archive(user_id, data)
        outcome = await self._archive_outcome(data)
        parsed = require_valid(outcome)
        await self._deps.screen.screen_images(user_id, parsed.files)
        detail = await self._insert(user_id, parsed, SkillAction.USER_IMPORTED, context)
        return ImportResultView(skill=detail, warnings=[finding_view(item) for item in outcome.warnings])

    async def update(
        self, user_id: UUID, skill_id: UUID, draft: SkillDraft, context: AuditContext
    ) -> UserSkillDetailView:
        kept = await self._kept_files(user_id, skill_id, draft.keep_files)
        parsed = require_valid(await self._deps.gate.run(partial(outcome_of_draft, draft, kept)))
        await self._deps.screen.screen_images(user_id, parsed.files)
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            await store.lock_user(user_id)
            record = await store.lock_skill(user_id, skill_id)
            if record is None:
                raise SkillNotFoundError
            if parsed.name != record.slug:
                raise SkillNameImmutableError("The name of a skill cannot change; create a new skill instead.")
            number = await store.latest_number(skill_id) + 1
            pruned = await self._make_room(session, store, user_id, skill_id)
            await self._require_storage(session, store, user_id, parsed)
            version_id = await self._store_version(session, store, VersionTarget(user_id, skill_id, number), parsed)
            await self._audit(
                session, SkillAction.USER_VERSION_ADDED, user_id, skill_id, context, version=number, pruned=len(pruned)
            )
            self._deps.enqueue_scan(session, version_id)
            fresh = await store.record_of(user_id, skill_id)
            versions = await store.versions_of(user_id, skill_id)
        for version in pruned:
            await self._deps.storage.delete_prefix(skill_version_prefix(user_id, version))
        if fresh is None:
            raise SkillNotFoundError
        return skill_detail(fresh, versions)

    async def rollback(self, user_id: UUID, skill_id: UUID, number: int, context: AuditContext) -> UserSkillDetailView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            if await store.lock_skill(user_id, skill_id) is None:
                raise SkillNotFoundError
            target = await store.version_of(user_id, skill_id, number)
            if target is None:
                raise SkillVersionNotFoundError
            if target.scan_status != ScanStatus.PASSED.value or not await store.roll_back(user_id, skill_id, number):
                raise SkillVersionNotPassedError
            await self._audit(session, SkillAction.USER_ROLLED_BACK, user_id, skill_id, context, version=number)
            record = await store.record_of(user_id, skill_id)
            versions = await store.versions_of(user_id, skill_id)
        if record is None:
            raise SkillNotFoundError
        return skill_detail(record, versions)

    async def set_enabled(
        self, user_id: UUID, skill_id: UUID, enabled: bool, context: AuditContext
    ) -> UserSkillDetailView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            if await store.lock_skill(user_id, skill_id) is None:
                raise SkillNotFoundError
            await store.set_enabled(user_id, skill_id, enabled)
            action = SkillAction.USER_ENABLED if enabled else SkillAction.USER_DISABLED
            await self._audit(session, action, user_id, skill_id, context)
            record = await store.record_of(user_id, skill_id)
            versions = await store.versions_of(user_id, skill_id)
        if record is None:
            raise SkillNotFoundError
        return skill_detail(record, versions)

    async def delete(self, user_id: UUID, skill_id: UUID, context: AuditContext) -> None:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            if await store.lock_skill(user_id, skill_id) is None:
                raise SkillNotFoundError
            await store.soft_delete(user_id, skill_id, self._deps.clock.now())
            await self._audit(session, SkillAction.USER_DELETED, user_id, skill_id, context)

    async def export(self, user_id: UUID, skill_id: UUID, number: int | None) -> ExportedSkill:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            record = await store.record_of(user_id, skill_id)
            if record is None:
                raise SkillNotFoundError
            wanted = number or record.current_version or record.latest_version
            row = await store.version_of(user_id, skill_id, wanted)
            if row is None:
                raise SkillVersionNotFoundError
            if number is None and record.current_version is None:
                raise SkillNotReadyError
            stored = await store.files_of(user_id, row.id)
        files = [SkillFileData(item.path, await self._read(item)) for item in stored]
        skill_md = render_skill_md(row.frontmatter, row.body).encode("utf-8")
        return ExportedSkill(f"{record.slug}.zip", build_archive(record.slug, skill_md, files))

    async def _insert(
        self, user_id: UUID, parsed: ParsedSkill, action: SkillAction, context: AuditContext
    ) -> UserSkillDetailView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            await store.lock_user(user_id)
            if await store.count_skills(user_id) >= await self._deps.settings.max_per_user(session):
                raise SkillLimitReachedError
            if await store.slug_taken(user_id, parsed.name):
                raise SkillSlugTakenError
            await self._require_storage(session, store, user_id, parsed)
            skill_id = await store.insert_skill(
                NewUserSkill(user_id, parsed.name, parsed.name, parsed.description, parsed.layer.value)
            )
            version_id = await self._store_version(session, store, VersionTarget(user_id, skill_id, 1), parsed)
            await self._audit(session, action, user_id, skill_id, context, version=1, files=len(parsed.files))
            self._deps.enqueue_scan(session, version_id)
            record = await store.record_of(user_id, skill_id)
            versions = await store.versions_of(user_id, skill_id)
        if record is None:
            raise SkillNotFoundError
        return skill_detail(record, versions)

    async def _make_room(
        self, session: AsyncSession, store: UserSkillStore, user_id: UUID, skill_id: UUID
    ) -> list[UUID]:
        limit = await self._deps.settings.max_versions_per_skill(session)
        excess = await store.version_count(skill_id) - (limit - 1)
        if excess <= 0:
            return []
        pruned = await store.prune_versions(user_id, skill_id, excess)
        if len(pruned) < excess:
            raise SkillVersionLimitReachedError
        return pruned

    async def _require_storage(
        self, session: AsyncSession, store: UserSkillStore, user_id: UUID, parsed: ParsedSkill
    ) -> None:
        incoming = len(parsed.body.encode("utf-8")) + sum(item.size for item in parsed.files)
        limit = await self._deps.settings.max_bytes_per_user(session)
        if await store.stored_bytes(user_id) + incoming > limit:
            raise SkillStorageLimitReachedError

    async def _store_version(
        self, session: AsyncSession, store: UserSkillStore, target: VersionTarget, parsed: ParsedSkill
    ) -> UUID:
        user_id = target.user_id
        version_id = await store.insert_version(
            NewUserVersion(
                skill_id=target.skill_id,
                user_id=user_id,
                number=target.number,
                body=parsed.body,
                frontmatter=parsed.frontmatter,
                checksum=parsed.checksum,
                layer=parsed.layer.value,
                warnings=[item.as_json() for item in parsed.warnings],
            )
        )
        for index, item in enumerate(parsed.files):
            asset = await self._deps.assets.store_bytes(
                session,
                item.data,
                AssetSpec(
                    key=skill_file_key(user_id, version_id, index, item.kind.extension),
                    kind=AssetKind.SKILL_FILE,
                    content_type=item.kind.content_type,
                    owner_user_id=user_id,
                ),
            )
            await store.insert_file(
                NewStoredFile(version_id, item.path, asset.id, item.kind.content_type, item.size, item.sha256)
            )
        return version_id

    async def _kept_files(self, user_id: UUID, skill_id: UUID, paths: Sequence[str]) -> list[SkillFileData]:
        if not paths:
            return []
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            record = await store.record_of(user_id, skill_id)
            if record is None:
                raise SkillNotFoundError
            stored = {
                item.path: item
                for item in await store.files_of(user_id, await self._latest_id(store, user_id, skill_id))
            }
        missing = [path for path in paths if path not in stored]
        if missing:
            raise SkillInvalidError(
                tuple(Finding("keep_file_missing", "The file to keep does not exist.", path) for path in missing)
            )
        return [SkillFileData(path, await self._read(stored[path])) for path in paths]

    @staticmethod
    async def _latest_id(store: UserSkillStore, user_id: UUID, skill_id: UUID) -> UUID:
        versions = await store.versions_of(user_id, skill_id)
        return versions[0].id

    async def _read(self, item: StoredFile) -> bytes:
        return b"".join([chunk async for chunk in self._deps.storage.get(item.storage_key)])

    async def _audit(
        self,
        session: AsyncSession,
        action: SkillAction,
        user_id: UUID,
        skill_id: UUID,
        context: AuditContext,
        **metadata: int,
    ) -> None:
        await record_audit(
            session,
            AuditEvent(
                action=action.value,
                actor_type=ActorType.USER,
                actor_user_id=user_id,
                target_type=AUDIT_TARGET,
                target_id=str(skill_id),
                metadata=dict(metadata),
            ),
            context,
        )
