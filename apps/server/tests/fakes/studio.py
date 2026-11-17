from collections.abc import AsyncGenerator, AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.storage import InMemoryStorage

from motionile.core.clock import FrozenClock
from motionile.core.db import run_after_commit, run_after_rollback
from motionile.core.errors import AppError, ConflictError
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.studio.domain import ACTIVE_EXPORT_STATUSES, AssetStatus, ExportStatus
from motionile.modules.studio.models import StudioAsset, StudioExport, StudioProject, StudioRevision
from motionile.modules.studio.ports import StudioDeps
from motionile.modules.studio.repository import DailySpend
from motionile.modules.studio.service import StudioService
from motionile.modules.studio.settings import StudioCharging, StudioLimits

EPOCH = datetime(2026, 11, 17, 9, 0, tzinfo=UTC)
LIMITS = StudioLimits(
    enabled=True,
    agent_enabled=True,
    max_projects_per_user=3,
    max_assets_per_project=4,
    upload_max_bytes=1024 * 1024,
    upload_max_seconds=600,
    transcript_max_seconds=600,
    agent_max_steps=3,
    agent_token_budget=200_000,
    max_assets_per_user_per_day=20,
    transcript_daily_seconds_per_user=600,
    transcript_cost_micros_per_minute=6000,
)
CHARGING = StudioCharging(
    agent_turn_credits=2,
    export_base_credits=2,
    export_millicredits_per_second_720p=100,
    export_millicredits_per_second_1080p=200,
)

type Row = StudioProject | StudioRevision | StudioAsset | StudioExport


class FakeSession:
    def __init__(self) -> None:
        self.info: dict[str, Any] = {}


@dataclass
class StudioWorld:
    clock: FrozenClock = field(default_factory=lambda: FrozenClock(EPOCH))
    projects: dict[UUID, StudioProject] = field(default_factory=dict[UUID, StudioProject])
    revisions: list[StudioRevision] = field(default_factory=list[StudioRevision])
    assets: dict[UUID, StudioAsset] = field(default_factory=dict[UUID, StudioAsset])
    exports: dict[UUID, StudioExport] = field(default_factory=dict[UUID, StudioExport])
    ticks: int = 0
    idle: bool = True
    pending_tasks: set[tuple[str, UUID]] = field(default_factory=set[tuple[str, UUID]])
    transcribed: list[tuple[UUID, int, datetime]] = field(default_factory=list[tuple[UUID, int, datetime]])
    reserved_credits: dict[UUID, int] = field(default_factory=dict[UUID, int])

    def stamp(self) -> datetime:
        self.ticks += 1
        return self.clock.now() + timedelta(microseconds=self.ticks)

    @asynccontextmanager
    async def transaction(self) -> AsyncGenerator[AsyncSession]:
        session = FakeSession()
        snapshot = self.snapshot()
        try:
            yield cast("AsyncSession", session)
        except BaseException:
            self.restore(snapshot)
            await run_after_rollback(cast("AsyncSession", session))
            raise
        await run_after_commit(cast("AsyncSession", session))

    def snapshot(self) -> dict[str, Any]:
        def copy(row: Row) -> dict[str, Any]:
            return {key: value for key, value in vars(row).items() if not key.startswith("_sa_")}

        return {
            "projects": {key: (row, copy(row)) for key, row in self.projects.items()},
            "revisions": list(self.revisions),
            "assets": {key: (row, copy(row)) for key, row in self.assets.items()},
            "exports": {key: (row, copy(row)) for key, row in self.exports.items()},
        }

    def restore(self, snapshot: dict[str, Any]) -> None:
        for name in ("projects", "assets", "exports"):
            rows: dict[UUID, Any] = {}
            for key, (row, values) in snapshot[name].items():
                for attribute, value in values.items():
                    setattr(row, attribute, value)
                rows[key] = row
            setattr(self, name, rows)
        self.revisions = snapshot["revisions"]

    def store(self, session: AsyncSession) -> "InMemoryStudioStore":
        del session
        return InMemoryStudioStore(self)


def page[RowT: StudioProject | StudioRevision | StudioExport](
    rows: Sequence[RowT], cursor: Cursor | None, limit: int
) -> list[RowT]:
    ordered = sorted(rows, key=lambda row: (row.created_at, row.id), reverse=True)
    if cursor is not None:
        ordered = [row for row in ordered if (row.created_at, row.id) < (cursor.created_at, cursor.id)]
    return ordered[: limit + 1]


class InMemoryStudioStore:
    def __init__(self, world: StudioWorld) -> None:
        self.world = world

    async def lock_user(self, user_id: UUID) -> None:
        del user_id

    async def count_projects(self, user_id: UUID) -> int:
        return sum(1 for project in self.world.projects.values() if project.user_id == user_id)

    async def add(self, row: Row) -> None:
        if getattr(row, "id", None) is None:
            row.id = new_id()
        now = self.world.stamp()
        if getattr(row, "created_at", None) is None:
            row.created_at = now
        if not isinstance(row, StudioRevision):
            row.updated_at = now
        if isinstance(row, StudioAsset | StudioExport) and getattr(row, "dispatch_attempts", None) is None:
            row.dispatch_attempts = 0
        if isinstance(row, StudioProject):
            self.world.projects[row.id] = row
        elif isinstance(row, StudioRevision):
            if any(item.project_id == row.project_id and item.number == row.number for item in self.world.revisions):
                raise ConflictError(code="duplicate_revision")
            if row in self.world.revisions:
                raise AppError("revisions are append-only")
            self.world.revisions.append(row)
        elif isinstance(row, StudioAsset):
            self.world.assets[row.id] = row
        else:
            self.world.exports[row.id] = row

    async def project(self, user_id: UUID, project_id: UUID, *, lock: bool = False) -> StudioProject | None:
        del lock
        project = self.world.projects.get(project_id)
        return project if project is not None and project.user_id == user_id else None

    async def projects(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[StudioProject]:
        return page([row for row in self.world.projects.values() if row.user_id == user_id], cursor, limit)

    async def all_projects(self, user_id: UUID) -> list[StudioProject]:
        return [row for row in self.world.projects.values() if row.user_id == user_id]

    async def delete_project(self, user_id: UUID, project_id: UUID) -> bool:
        project = await self.project(user_id, project_id)
        if project is None:
            return False
        del self.world.projects[project_id]
        self.world.revisions = [row for row in self.world.revisions if row.project_id != project_id]
        self.world.assets = {key: row for key, row in self.world.assets.items() if row.project_id != project_id}
        self.world.exports = {key: row for key, row in self.world.exports.items() if row.project_id != project_id}
        return True

    async def revision(self, user_id: UUID, project_id: UUID, number: int) -> StudioRevision | None:
        return next(
            (
                row
                for row in self.world.revisions
                if row.project_id == project_id and row.user_id == user_id and row.number == number
            ),
            None,
        )

    async def revisions(
        self, user_id: UUID, project_id: UUID, cursor: Cursor | None, limit: int
    ) -> list[StudioRevision]:
        rows = [row for row in self.world.revisions if row.project_id == project_id and row.user_id == user_id]
        return page(rows, cursor, limit)

    async def latest_snapshot(self, user_id: UUID, project_id: UUID, number: int) -> StudioRevision | None:
        rows = [
            row
            for row in self.world.revisions
            if row.project_id == project_id and row.user_id == user_id and row.number <= number and row.has_snapshot
        ]
        return max(rows, key=lambda row: row.number, default=None)

    async def revisions_between(self, user_id: UUID, project_id: UUID, after: int, upto: int) -> list[StudioRevision]:
        rows = [
            row
            for row in self.world.revisions
            if row.project_id == project_id and row.user_id == user_id and after < row.number <= upto
        ]
        return sorted(rows, key=lambda row: row.number)

    async def asset(self, user_id: UUID, project_id: UUID, asset_id: UUID) -> StudioAsset | None:
        asset = self.world.assets.get(asset_id)
        if asset is None or asset.user_id != user_id or asset.project_id != project_id:
            return None
        return asset

    async def assets(self, user_id: UUID, project_id: UUID) -> list[StudioAsset]:
        rows = [row for row in self.world.assets.values() if row.user_id == user_id and row.project_id == project_id]
        return sorted(rows, key=lambda row: (row.created_at, row.id))

    async def count_assets(self, project_id: UUID) -> int:
        return sum(1 for row in self.world.assets.values() if row.project_id == project_id)

    async def delete_asset(self, user_id: UUID, project_id: UUID, asset_id: UUID) -> bool:
        if await self.asset(user_id, project_id, asset_id) is None:
            return False
        del self.world.assets[asset_id]
        return True

    async def asset_for_task(self, asset_id: UUID) -> StudioAsset | None:
        return self.world.assets.get(asset_id)

    async def move_asset(
        self, asset_id: UUID, sources: Sequence[AssetStatus], target: AssetStatus, values: dict[str, Any]
    ) -> StudioAsset | None:
        asset = self.world.assets.get(asset_id)
        if asset is None or asset.status not in {status.value for status in sources}:
            return None
        asset.status = target.value
        asset.updated_at = self.world.stamp()
        for name, value in values.items():
            setattr(asset, name, value)
        return asset

    async def export(self, user_id: UUID, export_id: UUID, *, lock: bool = False) -> StudioExport | None:
        del lock
        export = self.world.exports.get(export_id)
        return export if export is not None and export.user_id == user_id else None

    async def export_by_key(self, user_id: UUID, key: str) -> StudioExport | None:
        return next(
            (row for row in self.world.exports.values() if row.user_id == user_id and row.idempotency_key == key), None
        )

    async def exports(self, user_id: UUID, project_id: UUID, cursor: Cursor | None, limit: int) -> list[StudioExport]:
        rows = [row for row in self.world.exports.values() if row.user_id == user_id and row.project_id == project_id]
        return page(rows, cursor, limit)

    async def active_exports(self, user_id: UUID, project_id: UUID | None) -> list[StudioExport]:
        terminal = {ExportStatus.COMPLETED.value, ExportStatus.FAILED.value, ExportStatus.CANCELLED.value}
        return [
            row
            for row in self.world.exports.values()
            if row.user_id == user_id
            and row.status not in terminal
            and (project_id is None or row.project_id == project_id)
        ]

    async def export_for_task(self, export_id: UUID, *, lock: bool = False) -> StudioExport | None:
        del lock
        return self.world.exports.get(export_id)

    async def move_export(
        self, export_id: UUID, sources: Sequence[ExportStatus], target: ExportStatus, values: dict[str, Any]
    ) -> StudioExport | None:
        export = self.world.exports.get(export_id)
        if export is None or export.status not in {status.value for status in sources}:
            return None
        export.status = target.value
        export.updated_at = self.world.stamp()
        for name, value in values.items():
            setattr(export, name, value)
        return export

    async def save_export(self, export_id: UUID, values: dict[str, Any]) -> StudioExport | None:
        export = self.world.exports.get(export_id)
        if export is None:
            return None
        export.updated_at = self.world.stamp()
        for name, value in values.items():
            setattr(export, name, value)
        return export

    async def renew_export(self, export_id: UUID, quiet_before: datetime, now: datetime) -> bool:
        export = self.world.exports.get(export_id)
        if export is None or export.updated_at >= quiet_before:
            return False
        export.updated_at = now
        return True

    async def export_idle(self, export_id: UUID) -> bool:
        del export_id
        return self.world.idle

    async def asset_idle(self, asset_id: UUID) -> bool:
        del asset_id
        return self.world.idle

    async def renew_asset(self, asset_id: UUID, quiet_before: datetime, now: datetime) -> bool:
        asset = self.world.assets.get(asset_id)
        if asset is None or asset.updated_at >= quiet_before:
            return False
        asset.updated_at = now
        return True

    async def mark_delivered(self, export_id: UUID, now: datetime) -> StudioExport | None:
        export = self.world.exports.get(export_id)
        if export is None or export.status != ExportStatus.COMPLETED.value or export.delivered_at is not None:
            return None
        export.delivered_at = now
        export.updated_at = self.world.stamp()
        return export

    async def stale_exports(self, before: datetime, limit: int) -> list[UUID]:
        rows = [
            export
            for export in self.world.exports.values()
            if ExportStatus(export.status) in ACTIVE_EXPORT_STATUSES and export.updated_at < before
        ]
        return [export.id for export in sorted(rows, key=lambda row: row.updated_at)][:limit]

    async def undelivered_exports(self, before: datetime, limit: int) -> list[UUID]:
        rows = [
            export
            for export in self.world.exports.values()
            if export.status == ExportStatus.COMPLETED.value
            and export.delivered_at is None
            and export.updated_at < before
        ]
        return [export.id for export in sorted(rows, key=lambda row: row.updated_at)][:limit]

    async def stale_assets(self, before: datetime, limit: int) -> list[UUID]:
        waiting = {AssetStatus.PENDING.value, AssetStatus.PROCESSING.value}
        rows = [asset for asset in self.world.assets.values() if asset.status in waiting and asset.updated_at < before]
        return [asset.id for asset in sorted(rows, key=lambda row: row.updated_at)][:limit]

    async def has_pending_task(self, task_name: str, argument: str, value: UUID) -> bool:
        del argument
        return (task_name, value) in self.world.pending_tasks

    async def ready_import(self, user_id: UUID, job_id: UUID, aspect: str) -> StudioAsset | None:
        return next(
            (
                asset
                for asset in self.world.assets.values()
                if asset.user_id == user_id
                and asset.source_job_id == job_id
                and asset.source_aspect == aspect
                and asset.status == AssetStatus.READY.value
            ),
            None,
        )

    async def daily_spend(self, user_id: UUID, since: datetime) -> DailySpend:
        exports = sum(
            1 for export in self.world.exports.values() if export.user_id == user_id and export.created_at >= since
        )
        return DailySpend(exports=exports, credits=self.world.reserved_credits.get(user_id, 0))

    async def transcribed_ms_since(self, user_id: UUID, since: datetime) -> int:
        return sum(ms for owner, ms, at in self.world.transcribed if owner == user_id and at >= since)


@dataclass
class StaticStudioSettings:
    limits_value: StudioLimits = LIMITS
    charging_value: StudioCharging = CHARGING

    async def limits(self, session: AsyncSession) -> StudioLimits:
        del session
        return self.limits_value

    async def charging(self, session: AsyncSession) -> StudioCharging:
        del session
        return self.charging_value


@dataclass
class Reservation:
    user_id: UUID
    amount: int
    ref_type: str
    ref_id: UUID
    status: str = "active"
    charged: int = 0


class InsufficientCreditsError(ConflictError):
    default_code = "insufficient_credits"


@dataclass
class FakeCredits:
    balance: int = 1_000
    reservations: dict[tuple[str, UUID], Reservation] = field(default_factory=dict[tuple[str, UUID], Reservation])

    async def reserve(  # noqa: PLR0913, PLR0917
        self, session: AsyncSession, user_id: UUID, amount: int, ref_type: str, ref_id: UUID, ttl: timedelta
    ) -> None:
        del session, ttl
        if amount <= 0:
            return
        if amount > self.available:
            raise InsufficientCreditsError
        self.reservations[ref_type, ref_id] = Reservation(user_id, amount, ref_type, ref_id)

    async def commit(self, session: AsyncSession, user_id: UUID, ref_type: str, ref_id: UUID, amount: int) -> int:
        del session, user_id
        reservation = self.reservations.get((ref_type, ref_id))
        if reservation is None or reservation.status != "active":
            return 0
        reservation.charged = min(amount, reservation.amount)
        reservation.status = "committed"
        self.balance -= reservation.charged
        return reservation.charged

    async def release(self, session: AsyncSession, user_id: UUID, ref_type: str, ref_id: UUID) -> None:
        del session, user_id
        reservation = self.reservations.get((ref_type, ref_id))
        if reservation is not None and reservation.status == "active":
            reservation.status = "released"

    @property
    def available(self) -> int:
        held = sum(item.amount for item in self.reservations.values() if item.status == "active")
        return self.balance - held


@dataclass
class FakeAdmission:
    refusal: AppError | None = None
    admitted: list[tuple[UUID, int]] = field(default_factory=list[tuple[UUID, int]])
    as_job: list[bool] = field(default_factory=list[bool])

    async def admit(self, session: AsyncSession, user_id: UUID, amount: int, *, counts_as_job: bool = True) -> None:
        del session
        if self.refusal is not None:
            raise self.refusal
        self.admitted.append((user_id, amount))
        self.as_job.append(counts_as_job)


@dataclass
class FakeSettlement:
    settled: list[tuple[str, UUID, int | None, bool]] = field(default_factory=list[tuple[str, UUID, int | None, bool]])

    async def settle(
        self, session: AsyncSession, reference_type: str, reference_id: UUID, *, charged: int | None, released: bool
    ) -> None:
        del session
        self.settled.append((reference_type, reference_id, charged, released))


class FakeUrls:
    async def signed_url(self, key: str, ttl: timedelta, *, owner_user_id: UUID | None = None) -> str:
        del ttl
        if owner_user_id is not None and f"/u/{owner_user_id}/" not in key:
            raise AppError("signing another user's object")
        return f"https://media.test/{key}?signed=1"


@dataclass
class FakeScreen:
    blocked: set[str] = field(default_factory=set[str])
    seen: list[str] = field(default_factory=list[str])

    async def screen(self, user_id: UUID, text: str) -> None:
        del user_id
        self.seen.append(text)
        if any(blocked in text for blocked in self.blocked):
            raise AppError("blocked", code="content_blocked")


class Ids:
    def __init__(self) -> None:
        self.issued: list[str] = []

    def __call__(self) -> str:
        value = str(new_id())
        self.issued.append(value)
        return value


@dataclass
class StudioHarness:
    world: StudioWorld
    storage: InMemoryStorage
    credits: FakeCredits
    admission: FakeAdmission
    settlement: FakeSettlement
    screen: FakeScreen
    settings: StaticStudioSettings
    service: StudioService


def build_studio_harness(storage_for: Callable[[StudioWorld], InMemoryStorage] | None = None) -> StudioHarness:
    world = StudioWorld()
    storage = storage_for(world) if storage_for is not None else InMemoryStorage()
    ledger = FakeCredits()
    admission = FakeAdmission()
    settlement = FakeSettlement()
    screen = FakeScreen()
    settings = StaticStudioSettings()
    deps = StudioDeps(
        transaction=world.transaction,
        store_factory=world.store,
        settings=settings,
        clock=world.clock,
        storage=storage,
        urls=FakeUrls(),
        url_ttl=timedelta(minutes=15),
        screen=screen,
        credits=ledger,
        admission=admission,
        settlement=settlement,
        new_id=Ids(),
    )
    return StudioHarness(world, storage, ledger, admission, settlement, screen, settings, StudioService(deps))


async def chunks_of(data: bytes) -> AsyncIterator[bytes]:
    yield data
