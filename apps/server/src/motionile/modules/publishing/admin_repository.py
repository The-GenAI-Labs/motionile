from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import ColumnElement, and_, case, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.publishing.checkpoints import UNCOLLECTED_KEY
from motionile.modules.publishing.domain import PublicationStatus, TargetStatus
from motionile.modules.publishing.models import Publication, PublicationTarget
from motionile.modules.publishing.repository import FRESH_ROWS


@dataclass(frozen=True, slots=True)
class MonitorFilter:
    status: PublicationStatus | None = None
    platform: str | None = None
    problem: str | None = None
    user_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class PlatformTotals:
    platform: str
    total: int
    published: int
    failed: int
    unknown: int
    cancelled: int
    seconds_to_publish: float | None
    credits_charged: int
    credits_uncollected: int


class AdminPublishingStore(Protocol):
    async def page(self, selection: MonitorFilter, cursor: Cursor | None, limit: int) -> list[Publication]: ...

    async def targets_by_publication(self, publication_ids: list[UUID]) -> dict[UUID, list[PublicationTarget]]: ...

    async def get_publication(self, publication_id: UUID) -> Publication | None: ...

    async def get_target(self, target_id: UUID) -> PublicationTarget | None: ...

    async def owner_of(self, publication_id: UUID) -> UUID | None: ...

    async def totals(self, since: datetime) -> list[PlatformTotals]: ...


class SqlAdminPublishingRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def page(self, selection: MonitorFilter, cursor: Cursor | None, limit: int) -> list[Publication]:
        statement = select(Publication)
        if selection.status is not None:
            statement = statement.where(Publication.status == selection.status.value)
        if selection.user_id is not None:
            statement = statement.where(Publication.user_id == selection.user_id)
        if selection.platform is not None:
            statement = statement.where(
                exists().where(
                    PublicationTarget.publication_id == Publication.id, PublicationTarget.platform == selection.platform
                )
            )
        if selection.problem is not None:
            wanted = TargetStatus.FAILED if selection.problem == "failed" else TargetStatus.UNKNOWN
            statement = statement.where(
                exists().where(
                    and_(PublicationTarget.publication_id == Publication.id, PublicationTarget.status == wanted.value)
                )
            )
        paged = keyset_page(
            statement, created_at=Publication.created_at, id_=Publication.id, cursor=cursor, limit=limit
        ).execution_options(**FRESH_ROWS)
        return list(await self._session.scalars(paged))

    async def targets_by_publication(self, publication_ids: list[UUID]) -> dict[UUID, list[PublicationTarget]]:
        grouped: dict[UUID, list[PublicationTarget]] = {identifier: [] for identifier in publication_ids}
        if not publication_ids:
            return grouped
        statement = (
            select(PublicationTarget)
            .where(PublicationTarget.publication_id.in_(publication_ids))
            .order_by(PublicationTarget.created_at, PublicationTarget.id)
            .execution_options(**FRESH_ROWS)
        )
        for target in await self._session.scalars(statement):
            grouped[target.publication_id].append(target)
        return grouped

    async def get_publication(self, publication_id: UUID) -> Publication | None:
        statement = select(Publication).where(Publication.id == publication_id).execution_options(**FRESH_ROWS)
        return await self._session.scalar(statement)

    async def get_target(self, target_id: UUID) -> PublicationTarget | None:
        statement = select(PublicationTarget).where(PublicationTarget.id == target_id).execution_options(**FRESH_ROWS)
        return await self._session.scalar(statement)

    async def owner_of(self, publication_id: UUID) -> UUID | None:
        return await self._session.scalar(select(Publication.user_id).where(Publication.id == publication_id))

    async def totals(self, since: datetime) -> list[PlatformTotals]:
        def count(status: TargetStatus) -> ColumnElement[int]:
            return func.count(case((PublicationTarget.status == status.value, 1)))

        statement = (
            select(
                PublicationTarget.platform,
                func.count(),
                count(TargetStatus.PUBLISHED),
                count(TargetStatus.FAILED),
                count(TargetStatus.UNKNOWN),
                count(TargetStatus.CANCELLED),
                func.avg(
                    case(
                        (
                            PublicationTarget.status == TargetStatus.PUBLISHED.value,
                            func.extract("epoch", PublicationTarget.published_at - Publication.started_at),
                        )
                    )
                ),
                func.coalesce(func.sum(PublicationTarget.credits_charged), 0),
                func.coalesce(func.sum(PublicationTarget.state[UNCOLLECTED_KEY].as_integer()), 0),
            )
            .join(Publication, Publication.id == PublicationTarget.publication_id)
            .where(PublicationTarget.created_at >= since)
            .group_by(PublicationTarget.platform)
            .order_by(PublicationTarget.platform)
        )
        rows = await self._session.execute(statement)
        return [
            PlatformTotals(
                platform=str(row[0]),
                total=int(row[1]),
                published=int(row[2]),
                failed=int(row[3]),
                unknown=int(row[4]),
                cancelled=int(row[5]),
                seconds_to_publish=float(row[6]) if row[6] is not None else None,
                credits_charged=int(row[7]),
                credits_uncollected=int(row[8]),
            )
            for row in rows.all()
        ]
