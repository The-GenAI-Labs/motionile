from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Final, Protocol
from uuid import UUID

from sqlalchemy import case, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor, keyset_page
from motionile.core.tasks.aggregate_lock import Aggregate, aggregate_is_idle
from motionile.modules.credits import CreditReservation, UsageRecord
from motionile.modules.studio.domain import (
    ACTIVE_EXPORT_STATUSES,
    AGENT_TURN_REFERENCE,
    EXPORT_REFERENCE,
    TRANSCRIPT_USAGE_STAGE,
    AssetStatus,
    ExportStatus,
)
from motionile.modules.studio.models import StudioAsset, StudioExport, StudioProject, StudioRevision

PROJECT_QUOTA_NAMESPACE: Final = "studio.projects"
FRESH: Final = {"populate_existing": True}
PENDING_TASK: Final = text(
    """
    SELECT EXISTS (
        SELECT 1 FROM procrastinate_jobs
        WHERE task_name = :task_name
          AND status IN ('todo', 'doing')
          AND args ->> :argument = :value
    )
    """
)
SPEND_REFERENCES: Final = (EXPORT_REFERENCE, AGENT_TURN_REFERENCE)
WAITING_ASSET_STATUSES: Final = (AssetStatus.PENDING.value, AssetStatus.PROCESSING.value)


@dataclass(frozen=True, slots=True)
class DailySpend:
    exports: int
    credits: int


type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type StoreFactory = Callable[[AsyncSession], "StudioStore"]


class StudioStore(Protocol):
    async def lock_user(self, user_id: UUID) -> None: ...

    async def count_projects(self, user_id: UUID) -> int: ...

    async def add(self, row: StudioProject | StudioRevision | StudioAsset | StudioExport) -> None: ...

    async def project(self, user_id: UUID, project_id: UUID, *, lock: bool = False) -> StudioProject | None: ...

    async def projects(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[StudioProject]: ...

    async def all_projects(self, user_id: UUID) -> list[StudioProject]: ...

    async def delete_project(self, user_id: UUID, project_id: UUID) -> bool: ...

    async def revision(self, user_id: UUID, project_id: UUID, number: int) -> StudioRevision | None: ...

    async def revisions(
        self, user_id: UUID, project_id: UUID, cursor: Cursor | None, limit: int
    ) -> list[StudioRevision]: ...

    async def latest_snapshot(self, user_id: UUID, project_id: UUID, number: int) -> StudioRevision | None: ...

    async def revisions_between(
        self, user_id: UUID, project_id: UUID, after: int, upto: int
    ) -> list[StudioRevision]: ...

    async def asset(self, user_id: UUID, project_id: UUID, asset_id: UUID) -> StudioAsset | None: ...

    async def assets(self, user_id: UUID, project_id: UUID) -> list[StudioAsset]: ...

    async def count_assets(self, project_id: UUID) -> int: ...

    async def delete_asset(self, user_id: UUID, project_id: UUID, asset_id: UUID) -> bool: ...

    async def asset_for_task(self, asset_id: UUID) -> StudioAsset | None: ...

    async def move_asset(
        self, asset_id: UUID, sources: Sequence[AssetStatus], target: AssetStatus, values: dict[str, Any]
    ) -> StudioAsset | None: ...

    async def export(self, user_id: UUID, export_id: UUID, *, lock: bool = False) -> StudioExport | None: ...

    async def export_by_key(self, user_id: UUID, key: str) -> StudioExport | None: ...

    async def exports(
        self, user_id: UUID, project_id: UUID, cursor: Cursor | None, limit: int
    ) -> list[StudioExport]: ...

    async def active_exports(self, user_id: UUID, project_id: UUID | None) -> list[StudioExport]: ...

    async def export_for_task(self, export_id: UUID, *, lock: bool = False) -> StudioExport | None: ...

    async def move_export(
        self, export_id: UUID, sources: Sequence[ExportStatus], target: ExportStatus, values: dict[str, Any]
    ) -> StudioExport | None: ...

    async def save_export(self, export_id: UUID, values: dict[str, Any]) -> StudioExport | None: ...

    async def renew_export(self, export_id: UUID, quiet_before: datetime, now: datetime) -> bool: ...

    async def export_idle(self, export_id: UUID) -> bool: ...

    async def asset_idle(self, asset_id: UUID) -> bool: ...

    async def renew_asset(self, asset_id: UUID, quiet_before: datetime, now: datetime) -> bool: ...

    async def mark_delivered(self, export_id: UUID, now: datetime) -> StudioExport | None: ...

    async def stale_exports(self, before: datetime, limit: int) -> list[UUID]: ...

    async def undelivered_exports(self, before: datetime, limit: int) -> list[UUID]: ...

    async def stale_assets(self, before: datetime, limit: int) -> list[UUID]: ...

    async def has_pending_task(self, task_name: str, argument: str, value: UUID) -> bool: ...

    async def ready_import(self, user_id: UUID, job_id: UUID, aspect: str) -> StudioAsset | None: ...

    async def daily_spend(self, user_id: UUID, since: datetime) -> DailySpend: ...

    async def transcribed_ms_since(self, user_id: UUID, since: datetime) -> int: ...


class SqlStudioRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def lock_user(self, user_id: UUID) -> None:
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"),
            {"name": f"{PROJECT_QUOTA_NAMESPACE}:{user_id}"},
        )

    async def count_projects(self, user_id: UUID) -> int:
        statement = select(func.count()).select_from(StudioProject).where(StudioProject.user_id == user_id)
        return int(await self.session.scalar(statement) or 0)

    async def add(self, row: StudioProject | StudioRevision | StudioAsset | StudioExport) -> None:
        self.session.add(row)
        await self.session.flush()
        await self.session.refresh(row)

    async def project(self, user_id: UUID, project_id: UUID, *, lock: bool = False) -> StudioProject | None:
        statement = (
            select(StudioProject)
            .where(StudioProject.id == project_id, StudioProject.user_id == user_id)
            .execution_options(**FRESH)
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def projects(self, user_id: UUID, cursor: Cursor | None, limit: int) -> list[StudioProject]:
        statement = select(StudioProject).where(StudioProject.user_id == user_id)
        paged = keyset_page(
            statement, created_at=StudioProject.created_at, id_=StudioProject.id, cursor=cursor, limit=limit
        )
        return list(await self.session.scalars(paged.execution_options(**FRESH)))

    async def all_projects(self, user_id: UUID) -> list[StudioProject]:
        statement = (
            select(StudioProject)
            .where(StudioProject.user_id == user_id)
            .order_by(StudioProject.created_at, StudioProject.id)
            .execution_options(**FRESH)
        )
        return list(await self.session.scalars(statement))

    async def delete_project(self, user_id: UUID, project_id: UUID) -> bool:
        statement = (
            delete(StudioProject)
            .where(StudioProject.id == project_id, StudioProject.user_id == user_id)
            .returning(StudioProject.id)
        )
        return await self.session.scalar(statement) is not None

    async def revision(self, user_id: UUID, project_id: UUID, number: int) -> StudioRevision | None:
        statement = select(StudioRevision).where(
            StudioRevision.project_id == project_id,
            StudioRevision.user_id == user_id,
            StudioRevision.number == number,
        )
        return await self.session.scalar(statement)

    async def revisions(
        self, user_id: UUID, project_id: UUID, cursor: Cursor | None, limit: int
    ) -> list[StudioRevision]:
        statement = select(StudioRevision).where(
            StudioRevision.project_id == project_id, StudioRevision.user_id == user_id
        )
        paged = keyset_page(
            statement, created_at=StudioRevision.created_at, id_=StudioRevision.id, cursor=cursor, limit=limit
        )
        return list(await self.session.scalars(paged))

    async def latest_snapshot(self, user_id: UUID, project_id: UUID, number: int) -> StudioRevision | None:
        statement = (
            select(StudioRevision)
            .where(
                StudioRevision.project_id == project_id,
                StudioRevision.user_id == user_id,
                StudioRevision.number <= number,
                StudioRevision.has_snapshot,
            )
            .order_by(StudioRevision.number.desc())
            .limit(1)
        )
        return await self.session.scalar(statement)

    async def revisions_between(self, user_id: UUID, project_id: UUID, after: int, upto: int) -> list[StudioRevision]:
        statement = (
            select(StudioRevision)
            .where(
                StudioRevision.project_id == project_id,
                StudioRevision.user_id == user_id,
                StudioRevision.number > after,
                StudioRevision.number <= upto,
            )
            .order_by(StudioRevision.number)
        )
        return list(await self.session.scalars(statement))

    async def asset(self, user_id: UUID, project_id: UUID, asset_id: UUID) -> StudioAsset | None:
        statement = (
            select(StudioAsset)
            .where(StudioAsset.id == asset_id, StudioAsset.project_id == project_id, StudioAsset.user_id == user_id)
            .execution_options(**FRESH)
        )
        return await self.session.scalar(statement)

    async def assets(self, user_id: UUID, project_id: UUID) -> list[StudioAsset]:
        statement = (
            select(StudioAsset)
            .where(StudioAsset.project_id == project_id, StudioAsset.user_id == user_id)
            .order_by(StudioAsset.created_at, StudioAsset.id)
            .execution_options(**FRESH)
        )
        return list(await self.session.scalars(statement))

    async def count_assets(self, project_id: UUID) -> int:
        statement = select(func.count()).select_from(StudioAsset).where(StudioAsset.project_id == project_id)
        return int(await self.session.scalar(statement) or 0)

    async def delete_asset(self, user_id: UUID, project_id: UUID, asset_id: UUID) -> bool:
        statement = (
            delete(StudioAsset)
            .where(StudioAsset.id == asset_id, StudioAsset.project_id == project_id, StudioAsset.user_id == user_id)
            .returning(StudioAsset.id)
        )
        return await self.session.scalar(statement) is not None

    async def asset_for_task(self, asset_id: UUID) -> StudioAsset | None:
        statement = select(StudioAsset).where(StudioAsset.id == asset_id).execution_options(**FRESH)
        return await self.session.scalar(statement)

    async def move_asset(
        self, asset_id: UUID, sources: Sequence[AssetStatus], target: AssetStatus, values: dict[str, Any]
    ) -> StudioAsset | None:
        statement = (
            update(StudioAsset)
            .where(StudioAsset.id == asset_id, StudioAsset.status.in_([status.value for status in sources]))
            .values(status=target.value, updated_at=func.now(), **values)
            .returning(StudioAsset)
            .execution_options(**FRESH)
        )
        return await self.session.scalar(statement)

    async def export(self, user_id: UUID, export_id: UUID, *, lock: bool = False) -> StudioExport | None:
        statement = (
            select(StudioExport)
            .where(StudioExport.id == export_id, StudioExport.user_id == user_id)
            .execution_options(**FRESH)
        )
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def export_by_key(self, user_id: UUID, key: str) -> StudioExport | None:
        statement = (
            select(StudioExport)
            .where(StudioExport.user_id == user_id, StudioExport.idempotency_key == key)
            .execution_options(**FRESH)
        )
        return await self.session.scalar(statement)

    async def exports(self, user_id: UUID, project_id: UUID, cursor: Cursor | None, limit: int) -> list[StudioExport]:
        statement = select(StudioExport).where(StudioExport.project_id == project_id, StudioExport.user_id == user_id)
        paged = keyset_page(
            statement, created_at=StudioExport.created_at, id_=StudioExport.id, cursor=cursor, limit=limit
        )
        return list(await self.session.scalars(paged.execution_options(**FRESH)))

    async def active_exports(self, user_id: UUID, project_id: UUID | None) -> list[StudioExport]:
        statement = select(StudioExport).where(
            StudioExport.user_id == user_id,
            StudioExport.status.in_([status.value for status in ACTIVE_EXPORT_STATUSES]),
        )
        if project_id is not None:
            statement = statement.where(StudioExport.project_id == project_id)
        return list(await self.session.scalars(statement.with_for_update().execution_options(**FRESH)))

    async def export_for_task(self, export_id: UUID, *, lock: bool = False) -> StudioExport | None:
        statement = select(StudioExport).where(StudioExport.id == export_id).execution_options(**FRESH)
        if lock:
            statement = statement.with_for_update()
        return await self.session.scalar(statement)

    async def move_export(
        self, export_id: UUID, sources: Sequence[ExportStatus], target: ExportStatus, values: dict[str, Any]
    ) -> StudioExport | None:
        statement = (
            update(StudioExport)
            .where(StudioExport.id == export_id, StudioExport.status.in_([status.value for status in sources]))
            .values(status=target.value, updated_at=func.now(), **values)
            .returning(StudioExport)
            .execution_options(**FRESH)
        )
        return await self.session.scalar(statement)

    async def save_export(self, export_id: UUID, values: dict[str, Any]) -> StudioExport | None:
        statement = (
            update(StudioExport)
            .where(StudioExport.id == export_id)
            .values(updated_at=func.now(), **values)
            .returning(StudioExport)
            .execution_options(**FRESH)
        )
        return await self.session.scalar(statement)

    async def renew_export(self, export_id: UUID, quiet_before: datetime, now: datetime) -> bool:
        statement = (
            update(StudioExport)
            .where(StudioExport.id == export_id, StudioExport.updated_at < quiet_before)
            .values(updated_at=now)
            .returning(StudioExport.id)
        )
        return await self.session.scalar(statement) is not None

    async def export_idle(self, export_id: UUID) -> bool:
        return await aggregate_is_idle(self.session, Aggregate.STUDIO_EXPORT, export_id)

    async def asset_idle(self, asset_id: UUID) -> bool:
        return await aggregate_is_idle(self.session, Aggregate.STUDIO_ASSET, asset_id)

    async def renew_asset(self, asset_id: UUID, quiet_before: datetime, now: datetime) -> bool:
        statement = (
            update(StudioAsset)
            .where(StudioAsset.id == asset_id, StudioAsset.updated_at < quiet_before)
            .values(updated_at=now)
            .returning(StudioAsset.id)
        )
        return await self.session.scalar(statement) is not None

    async def mark_delivered(self, export_id: UUID, now: datetime) -> StudioExport | None:
        statement = (
            update(StudioExport)
            .where(
                StudioExport.id == export_id,
                StudioExport.status == ExportStatus.COMPLETED.value,
                StudioExport.delivered_at.is_(None),
            )
            .values(delivered_at=now, updated_at=func.now())
            .returning(StudioExport)
            .execution_options(**FRESH)
        )
        return await self.session.scalar(statement)

    async def stale_exports(self, before: datetime, limit: int) -> list[UUID]:
        statement = (
            select(StudioExport.id)
            .where(
                StudioExport.status.in_([status.value for status in ACTIVE_EXPORT_STATUSES]),
                StudioExport.updated_at < before,
            )
            .order_by(StudioExport.updated_at)
            .limit(limit)
        )
        return list(await self.session.scalars(statement))

    async def undelivered_exports(self, before: datetime, limit: int) -> list[UUID]:
        statement = (
            select(StudioExport.id)
            .where(
                StudioExport.status == ExportStatus.COMPLETED.value,
                StudioExport.delivered_at.is_(None),
                StudioExport.updated_at < before,
            )
            .order_by(StudioExport.updated_at)
            .limit(limit)
        )
        return list(await self.session.scalars(statement))

    async def stale_assets(self, before: datetime, limit: int) -> list[UUID]:
        statement = (
            select(StudioAsset.id)
            .where(StudioAsset.status.in_(WAITING_ASSET_STATUSES), StudioAsset.updated_at < before)
            .order_by(StudioAsset.updated_at)
            .limit(limit)
        )
        return list(await self.session.scalars(statement))

    async def has_pending_task(self, task_name: str, argument: str, value: UUID) -> bool:
        parameters = {"task_name": task_name, "argument": argument, "value": str(value)}
        return bool(await self.session.scalar(PENDING_TASK, parameters))

    async def ready_import(self, user_id: UUID, job_id: UUID, aspect: str) -> StudioAsset | None:
        statement = (
            select(StudioAsset)
            .where(
                StudioAsset.user_id == user_id,
                StudioAsset.source_job_id == job_id,
                StudioAsset.source_aspect == aspect,
                StudioAsset.status == AssetStatus.READY.value,
            )
            .order_by(StudioAsset.processed_at.desc())
            .limit(1)
            .execution_options(**FRESH)
        )
        return await self.session.scalar(statement)

    async def daily_spend(self, user_id: UUID, since: datetime) -> DailySpend:
        exports = (
            select(func.count())
            .select_from(StudioExport)
            .where(StudioExport.user_id == user_id, StudioExport.created_at >= since)
        )
        held = func.coalesce(
            func.sum(
                case(
                    (CreditReservation.status == "active", CreditReservation.amount),
                    (CreditReservation.status == "committed", CreditReservation.committed_amount),
                    else_=0,
                )
            ),
            0,
        )
        reserved = select(held).where(
            CreditReservation.user_id == user_id,
            CreditReservation.ref_type.in_(SPEND_REFERENCES),
            CreditReservation.created_at >= since,
        )
        return DailySpend(
            exports=int(await self.session.scalar(exports) or 0), credits=int(await self.session.scalar(reserved) or 0)
        )

    async def transcribed_ms_since(self, user_id: UUID, since: datetime) -> int:
        statement = select(func.coalesce(func.sum(UsageRecord.audio_ms), 0)).where(
            UsageRecord.user_id == user_id,
            UsageRecord.stage == TRANSCRIPT_USAGE_STAGE,
            UsageRecord.created_at >= since,
        )
        return int(await self.session.scalar(statement) or 0)
