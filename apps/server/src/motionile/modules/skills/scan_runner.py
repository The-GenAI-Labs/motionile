import hashlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.storage.base import Storage
from motionile.modules.audit import ActorType, AuditEvent
from motionile.modules.audit import record as record_audit
from motionile.modules.skills.domain import AUDIT_TARGET, SkillAction
from motionile.modules.skills.exceptions import SkillEmbeddingDimensionsError
from motionile.modules.skills.models import EMBEDDING_DIMENSIONS
from motionile.modules.skills.scanner import Reason, ScanSubject, ScanVerdict, SkillScanner
from motionile.modules.skills.screening import SkillTextScreen
from motionile.modules.skills.user_domain import (
    KIND_BY_CONTENT_TYPE,
    PENDING_SWEEP_AGE_MINUTES,
    ScanStatus,
    can_scan_transition,
)
from motionile.modules.skills.user_repository import ScanTarget, StoredFile, Transaction, UserStoreFactory
from motionile.modules.skills.validator import ValidatedFile

logger = structlog.get_logger(__name__)

SWEEP_BATCH: Final = 100
SWEEP_HORIZON: Final = timedelta(days=7)
SAFETY_SOURCE: Final = "safety"

type Defer = Callable[[UUID], Awaitable[None]]


def safety_text(subject: ScanSubject) -> str:
    return "\n\n".join((subject.name, subject.description, subject.body))


class ScanOutcome(StrEnum):
    PASSED = "passed"
    FLAGGED = "flagged"
    SKIPPED = "skipped"


@dataclass(frozen=True, slots=True)
class ScanDeps:
    transaction: Transaction
    store_factory: UserStoreFactory
    scanner: SkillScanner
    storage: Storage
    clock: Clock
    text_screen: SkillTextScreen


class SkillScanRunner:
    def __init__(self, deps: ScanDeps) -> None:
        self._deps = deps

    async def scan(self, version_id: UUID) -> ScanOutcome:
        if self._deps.scanner.embedding_dimensions != EMBEDDING_DIMENSIONS:
            raise SkillEmbeddingDimensionsError
        loaded = await self._load(version_id)
        if loaded is None:
            return ScanOutcome.SKIPPED
        target, subject = loaded
        ruled = self._deps.scanner.rule_verdict(subject)
        if ruled is not None:
            return await self._finish(target, ruled, None)
        safety = await self._deps.text_screen.check(target.user_id, target.version_id, safety_text(subject))
        if safety.outcome == "unavailable":
            logger.warning("skills.scan_safety_unavailable", version_id=str(target.version_id))
            return ScanOutcome.SKIPPED
        if safety.outcome == "refused":
            refused = ScanVerdict(reasons=(Reason(safety.reason_code or "safety_refused", SAFETY_SOURCE),), warnings=())
            return await self._finish(target, refused, None)
        verdict = await self._deps.scanner.judge(subject)
        vector = None if verdict.flagged else await self._deps.scanner.embed(subject)
        return await self._finish(target, verdict, vector)

    async def pending_ids(self) -> list[UUID]:
        now = self._deps.clock.now()
        async with self._deps.transaction() as session:
            return await self._deps.store_factory(session).pending_versions(
                now - timedelta(minutes=PENDING_SWEEP_AGE_MINUTES), now - SWEEP_HORIZON, SWEEP_BATCH
            )

    async def recover(self, defer: Defer) -> int:
        ids = await self.pending_ids()
        for version_id in ids:
            await defer(version_id)
        return len(ids)

    async def _load(self, version_id: UUID) -> tuple[ScanTarget, ScanSubject] | None:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            target = await store.scan_target(version_id)
            if target is None or target.scan_status != ScanStatus.PENDING.value:
                return None
            stored = await store.files_of(target.user_id, version_id)
        files = tuple([await self._validated(item) for item in stored])
        subject = ScanSubject(
            version_id=target.version_id,
            user_id=target.user_id,
            name=target.name,
            description=target.description,
            body=target.body,
            files=files,
        )
        return target, subject

    async def _validated(self, item: StoredFile) -> ValidatedFile:
        data = b"".join([chunk async for chunk in self._deps.storage.get(item.storage_key)])
        return ValidatedFile(item.path, KIND_BY_CONTENT_TYPE[item.content_type], data, hashlib.sha256(data).digest())

    async def _finish(self, target: ScanTarget, verdict: ScanVerdict, vector: list[float] | None) -> ScanOutcome:
        status = ScanStatus.FLAGGED if verdict.flagged else ScanStatus.PASSED
        if not can_scan_transition(ScanStatus.PENDING, status):
            return ScanOutcome.SKIPPED
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            if not await store.finish_scan(target.version_id, status.value, verdict.report(), self._deps.clock.now()):
                return ScanOutcome.SKIPPED
            activated = False
            if vector is not None:
                await store.upsert_embedding(target.version_id, vector, self._deps.scanner.embedding_model)
                activated = await store.activate(target.version_id)
            await self._audit(session, target, verdict, activated)
        logger.info("skills.scan_finished", version_id=str(target.version_id), status=status.value, activated=activated)
        return ScanOutcome(status.value)

    async def _audit(self, session: AsyncSession, target: ScanTarget, verdict: ScanVerdict, activated: bool) -> None:
        action = SkillAction.VERSION_FLAGGED if verdict.flagged else SkillAction.VERSION_PASSED
        await record_audit(
            session,
            AuditEvent(
                action=action.value,
                actor_type=ActorType.SYSTEM,
                target_type=AUDIT_TARGET,
                target_id=str(target.skill_id),
                metadata={
                    "owner": str(target.user_id),
                    "version": target.version,
                    "activated": activated,
                    "codes": sorted({reason.code for reason in verdict.reasons}),
                },
            ),
        )
