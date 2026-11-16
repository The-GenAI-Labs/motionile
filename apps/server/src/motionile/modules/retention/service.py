from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.errors import AppError
from motionile.modules.audit import ActorType, AuditContext, AuditEvent
from motionile.modules.retention.rules import BATCH_SIZE, DELETE_RULES, SCRUB_RULES, RetentionRule, ScrubRule

RELEASED_JOB_RETENTION: Final = timedelta(days=180)
PENDING_ASSET_RETENTION: Final = timedelta(hours=24)
TESTBED_RENDER_RETENTION: Final = timedelta(days=14)
SWEEP_BATCH: Final = 200
MAX_BATCHES: Final = 200
AUDIT_ACTION: Final = "retention.purged"

logger = structlog.get_logger(__name__)


class RetentionStore(Protocol):
    async def delete_batch(self, rule: RetentionRule, now: datetime) -> int: ...

    async def scrub_batch(self, rule: ScrubRule, now: datetime) -> int: ...

    async def released_jobs(self, before: datetime, limit: int) -> list[tuple[UUID, UUID]]: ...

    async def stale_pending_assets(self, before: datetime, limit: int) -> list[tuple[UUID, UUID | None]]: ...

    async def finished_testbed_renders(self, before: datetime, limit: int) -> list[tuple[UUID, UUID]]: ...


type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], RetentionStore]
type OwnedDeleter = Callable[[AsyncSession, UUID, UUID], Awaitable[None]]
type AssetDeleter = Callable[[AsyncSession, UUID | None, UUID], Awaitable[None]]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[object]]


@dataclass(frozen=True, slots=True)
class RetentionDeps:
    transaction: Transaction
    store: StoreFactory
    clock: Clock
    delete_job: OwnedDeleter
    delete_asset: AssetDeleter
    delete_render: OwnedDeleter
    audit: AuditRecorder
    delete_rules: Sequence[RetentionRule] = DELETE_RULES
    scrub_rules: Sequence[ScrubRule] = SCRUB_RULES


@dataclass(slots=True)
class RetentionReport:
    counts: dict[str, int] = field(default_factory=dict[str, int])
    skipped: dict[str, int] = field(default_factory=dict[str, int])

    def add(self, name: str, count: int) -> None:
        self.counts[name] = self.counts.get(name, 0) + count

    def skip(self, name: str) -> None:
        self.skipped[name] = self.skipped.get(name, 0) + 1


class RetentionService:
    def __init__(self, deps: RetentionDeps) -> None:
        self._deps = deps

    async def run(self) -> RetentionReport:
        now = self._deps.clock.now()
        report = RetentionReport()
        for rule in self._deps.delete_rules:
            report.add(rule.name, await self._repeat(lambda store, rule=rule: store.delete_batch(rule, now)))
        for scrub in self._deps.scrub_rules:
            report.add(scrub.name, await self._repeat(lambda store, scrub=scrub: store.scrub_batch(scrub, now)))
        await self._sweep_jobs(now - RELEASED_JOB_RETENTION, report)
        await self._sweep_assets(now - PENDING_ASSET_RETENTION, report)
        await self._sweep_renders(now - TESTBED_RENDER_RETENTION, report)
        async with self._deps.transaction() as session:
            await self._deps.audit(
                session,
                AuditEvent(
                    action=AUDIT_ACTION,
                    actor_type=ActorType.SYSTEM,
                    target_type="retention",
                    metadata={"counts": dict(report.counts), "skipped": dict(report.skipped)},
                ),
                None,
            )
        logger.info("retention.purged", counts=report.counts, skipped=report.skipped)
        return report

    async def _repeat(self, batch: Callable[[RetentionStore], Awaitable[int]]) -> int:
        total = 0
        for _ in range(MAX_BATCHES):
            async with self._deps.transaction() as session:
                removed = await batch(self._deps.store(session))
            total += removed
            if removed < BATCH_SIZE:
                break
        return total

    async def _sweep_jobs(self, before: datetime, report: RetentionReport) -> None:
        async with self._deps.transaction() as session:
            jobs = await self._deps.store(session).released_jobs(before, SWEEP_BATCH)
        for job_id, user_id in jobs:
            await self._one("jobs", report, lambda session, j=job_id, u=user_id: self._deps.delete_job(session, u, j))

    async def _sweep_assets(self, before: datetime, report: RetentionReport) -> None:
        async with self._deps.transaction() as session:
            assets = await self._deps.store(session).stale_pending_assets(before, SWEEP_BATCH)
        for asset_id, owner in assets:
            await self._one(
                "pending_assets", report, lambda session, a=asset_id, o=owner: self._deps.delete_asset(session, o, a)
            )

    async def _sweep_renders(self, before: datetime, report: RetentionReport) -> None:
        async with self._deps.transaction() as session:
            renders = await self._deps.store(session).finished_testbed_renders(before, SWEEP_BATCH)
        for render_id, owner in renders:
            await self._one(
                "testbed_renders",
                report,
                lambda session, r=render_id, o=owner: self._deps.delete_render(session, o, r),
            )

    async def _one(self, name: str, report: RetentionReport, action: Callable[[AsyncSession], Awaitable[None]]) -> None:
        try:
            async with self._deps.transaction() as session:
                await action(session)
        except AppError as error:
            logger.info("retention.item_skipped", rule=name, code=error.code)
            report.skip(name)
            return
        report.add(name, 1)
