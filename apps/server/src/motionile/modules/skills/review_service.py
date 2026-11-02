from dataclasses import dataclass
from typing import Final
from uuid import UUID

from motionile.core.clock import Clock
from motionile.core.pagination import Cursor
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.audit import record as record_audit
from motionile.modules.skills.domain import AUDIT_TARGET, SkillAction
from motionile.modules.skills.exceptions import SkillVersionNotFlaggedError, SkillVersionNotFoundError
from motionile.modules.skills.scanner import ScanSubject, SkillScanner
from motionile.modules.skills.user_domain import ScanStatus, can_scan_transition
from motionile.modules.skills.user_repository import FlaggedRow, Transaction, UserStoreFactory
from motionile.modules.skills.user_schemas import OverrideView

FLAGGED_LISTED_ACTION: Final = "skills.flagged_listed"


@dataclass(frozen=True, slots=True)
class ReviewDeps:
    transaction: Transaction
    store_factory: UserStoreFactory
    scanner: SkillScanner
    clock: Clock


@dataclass(frozen=True, slots=True)
class FlaggedListing:
    items: list[FlaggedRow]
    next_cursor: Cursor | None


class SkillReviewService:
    def __init__(self, deps: ReviewDeps) -> None:
        self._deps = deps

    async def flagged(self, admin_id: UUID, cursor: Cursor | None, limit: int, context: AuditContext) -> FlaggedListing:
        async with self._deps.transaction() as session:
            rows = await self._deps.store_factory(session).flagged_page(cursor, limit)
            shown = rows[:limit]
            await record_audit(
                session,
                AuditEvent(
                    action=FLAGGED_LISTED_ACTION,
                    actor_type=ActorType.ADMIN,
                    actor_user_id=admin_id,
                    target_type=AUDIT_TARGET,
                    metadata={"count": len(shown)},
                ),
                context,
            )
        next_cursor = Cursor(shown[-1].created_at, shown[-1].version_id) if len(rows) > limit and shown else None
        return FlaggedListing(shown, next_cursor)

    async def override(self, admin_id: UUID, version_id: UUID, reason: str, context: AuditContext) -> OverrideView:
        async with self._deps.transaction() as session:
            target = await self._deps.store_factory(session).scan_target(version_id)
        if target is None:
            raise SkillVersionNotFoundError
        if target.scan_status != ScanStatus.FLAGGED.value or not can_scan_transition(
            ScanStatus.FLAGGED, ScanStatus.PASSED
        ):
            raise SkillVersionNotFlaggedError
        subject = ScanSubject(target.version_id, target.user_id, target.name, target.description, target.body)
        vector = await self._deps.scanner.embed(subject)
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            if not await store.override(version_id, admin_id, reason):
                raise SkillVersionNotFlaggedError
            await store.upsert_embedding(version_id, vector, self._deps.scanner.embedding_model)
            activated = await store.activate(version_id)
            await record_audit(
                session,
                AuditEvent(
                    action=SkillAction.VERSION_OVERRIDDEN.value,
                    actor_type=ActorType.ADMIN,
                    actor_user_id=admin_id,
                    target_type=AUDIT_TARGET,
                    target_id=str(target.skill_id),
                    metadata={
                        "version_id": str(version_id),
                        "version": target.version,
                        "owner": str(target.user_id),
                        "reason": reason,
                        "activated": activated,
                    },
                ),
                context,
            )
        return OverrideView(
            version_id=version_id, skill_id=target.skill_id, version=target.version, activated=activated
        )
