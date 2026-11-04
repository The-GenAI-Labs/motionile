from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, cast
from uuid import UUID

from sqlalchemy import and_, delete, func, or_, select, update

from motionile.core.pagination import Cursor, keyset_page
from motionile.modules.publishing.domain import MAX_AUTO_RECONCILES, PublicationStatus, TargetStatus
from motionile.modules.publishing.models import ConnectedAccount, Publication, PublicationTarget
from motionile.modules.publishing.repository import FRESH_ROWS, PublishingStore, SqlPublishingRepository
from motionile.modules.users import User

REUSE_SCAN_LIMIT = 25


@dataclass(frozen=True, slots=True)
class DuePublication:
    user_id: UUID
    publication_id: UUID


@dataclass(frozen=True, slots=True)
class StalledTarget:
    user_id: UUID
    publication_id: UUID
    target_id: UUID
    status: TargetStatus


class PublicationStore(PublishingStore, Protocol):
    async def add_publication(self, publication: Publication, targets: Sequence[PublicationTarget]) -> None: ...

    async def add_targets(self, targets: Sequence[PublicationTarget]) -> None: ...

    async def remove_targets(self, publication_id: UUID, target_ids: Collection[UUID]) -> None: ...

    async def get_publication(
        self, user_id: UUID, publication_id: UUID, *, lock: bool = False
    ) -> Publication | None: ...

    async def targets_of(self, user_id: UUID, publication_id: UUID) -> list[PublicationTarget]: ...

    async def targets_for(
        self, user_id: UUID, publication_ids: Collection[UUID]
    ) -> dict[UUID, list[PublicationTarget]]: ...

    async def get_target(self, user_id: UUID, target_id: UUID, *, lock: bool = False) -> PublicationTarget | None: ...

    async def page_publications(
        self,
        user_id: UUID,
        cursor: Cursor | None,
        limit: int,
        *,
        status: PublicationStatus | None,
        job_id: UUID | None,
    ) -> list[Publication]: ...

    async def save_publication(self, publication: Publication) -> None: ...

    async def save_target(self, target: PublicationTarget) -> None: ...

    async def update_publication(
        self,
        user_id: UUID,
        publication_id: UUID,
        expected: Collection[PublicationStatus],
        values: Mapping[str, Any],
    ) -> Publication | None: ...

    async def update_target(
        self, user_id: UUID, target_id: UUID, expected: Collection[TargetStatus], values: Mapping[str, Any]
    ) -> PublicationTarget | None: ...

    async def due_scheduled(self, now: datetime, limit: int) -> list[DuePublication]: ...

    async def stalled_targets(self, before: datetime, limit: int) -> list[StalledTarget]: ...

    async def reusable_renders(self, user_id: UUID, job_id: UUID, aspect: str) -> list[UUID]: ...

    async def accounts_by_ids(self, user_id: UUID, account_ids: Collection[UUID]) -> dict[UUID, ConnectedAccount]: ...

    async def user_is_active(self, user_id: UUID) -> bool: ...

    async def open_publications(self, user_id: UUID) -> list[Publication]: ...

    async def publications_of_job(self, user_id: UUID, job_id: UUID) -> list[Publication]: ...

    async def delete_publication(self, user_id: UUID, publication_id: UUID) -> None: ...


class SqlPublicationRepository(SqlPublishingRepository):
    async def add_publication(self, publication: Publication, targets: Sequence[PublicationTarget]) -> None:
        self._session.add(publication)
        await self._session.flush()
        await self.add_targets(targets)
        await self._session.refresh(publication)

    async def add_targets(self, targets: Sequence[PublicationTarget]) -> None:
        self._session.add_all(targets)
        await self._session.flush()
        for target in targets:
            await self._session.refresh(target)

    async def remove_targets(self, publication_id: UUID, target_ids: Collection[UUID]) -> None:
        if not target_ids:
            return
        await self._session.execute(
            delete(PublicationTarget).where(
                PublicationTarget.publication_id == publication_id, PublicationTarget.id.in_(target_ids)
            )
        )
        await self._session.flush()

    async def get_publication(self, user_id: UUID, publication_id: UUID, *, lock: bool = False) -> Publication | None:
        statement = (
            select(Publication)
            .where(Publication.id == publication_id, Publication.user_id == user_id)
            .execution_options(**FRESH_ROWS)
        )
        if lock:
            statement = statement.with_for_update()
        return await self._session.scalar(statement)

    async def targets_of(self, user_id: UUID, publication_id: UUID) -> list[PublicationTarget]:
        statement = (
            select(PublicationTarget)
            .join(Publication, Publication.id == PublicationTarget.publication_id)
            .where(Publication.id == publication_id, Publication.user_id == user_id)
            .order_by(PublicationTarget.created_at, PublicationTarget.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self._session.scalars(statement))

    async def targets_for(
        self, user_id: UUID, publication_ids: Collection[UUID]
    ) -> dict[UUID, list[PublicationTarget]]:
        grouped: dict[UUID, list[PublicationTarget]] = {identifier: [] for identifier in publication_ids}
        if not publication_ids:
            return grouped
        statement = (
            select(PublicationTarget)
            .join(Publication, Publication.id == PublicationTarget.publication_id)
            .where(Publication.id.in_(publication_ids), Publication.user_id == user_id)
            .order_by(PublicationTarget.created_at, PublicationTarget.id)
            .execution_options(**FRESH_ROWS)
        )
        for target in await self._session.scalars(statement):
            grouped[target.publication_id].append(target)
        return grouped

    async def get_target(self, user_id: UUID, target_id: UUID, *, lock: bool = False) -> PublicationTarget | None:
        statement = (
            select(PublicationTarget)
            .join(Publication, Publication.id == PublicationTarget.publication_id)
            .where(PublicationTarget.id == target_id, Publication.user_id == user_id)
            .execution_options(**FRESH_ROWS)
        )
        if lock:
            statement = statement.with_for_update(of=PublicationTarget)
        return await self._session.scalar(statement)

    async def page_publications(
        self,
        user_id: UUID,
        cursor: Cursor | None,
        limit: int,
        *,
        status: PublicationStatus | None,
        job_id: UUID | None,
    ) -> list[Publication]:
        statement = select(Publication).where(Publication.user_id == user_id)
        if status is not None:
            statement = statement.where(Publication.status == status.value)
        if job_id is not None:
            statement = statement.where(Publication.job_id == job_id)
        paged = keyset_page(
            statement, created_at=Publication.created_at, id_=Publication.id, cursor=cursor, limit=limit
        ).execution_options(**FRESH_ROWS)
        return list(await self._session.scalars(paged))

    async def save_publication(self, publication: Publication) -> None:
        await self._session.flush()
        await self._session.refresh(publication)

    async def save_target(self, target: PublicationTarget) -> None:
        await self._session.flush()
        await self._session.refresh(target)

    async def update_publication(
        self,
        user_id: UUID,
        publication_id: UUID,
        expected: Collection[PublicationStatus],
        values: Mapping[str, Any],
    ) -> Publication | None:
        statement = (
            update(Publication)
            .where(
                Publication.id == publication_id,
                Publication.user_id == user_id,
                Publication.status.in_([status.value for status in expected]),
            )
            .values(**values, updated_at=func.now())
            .returning(Publication)
            .execution_options(**FRESH_ROWS)
        )
        return await self._session.scalar(statement)

    async def update_target(
        self, user_id: UUID, target_id: UUID, expected: Collection[TargetStatus], values: Mapping[str, Any]
    ) -> PublicationTarget | None:
        owned = select(Publication.id).where(Publication.user_id == user_id)
        statement = (
            update(PublicationTarget)
            .where(
                PublicationTarget.id == target_id,
                PublicationTarget.publication_id.in_(owned),
                PublicationTarget.status.in_([status.value for status in expected]),
            )
            .values(**values, updated_at=func.now())
            .returning(PublicationTarget)
            .execution_options(**FRESH_ROWS)
        )
        return await self._session.scalar(statement)

    async def due_scheduled(self, now: datetime, limit: int) -> list[DuePublication]:
        statement = (
            select(Publication.user_id, Publication.id)
            .join(User, User.id == Publication.user_id)
            .where(
                Publication.status == PublicationStatus.SCHEDULED.value,
                Publication.scheduled_at <= now,
                User.deleted_at.is_(None),
            )
            .order_by(Publication.scheduled_at, Publication.id)
            .limit(limit)
        )
        rows = await self._session.execute(statement)
        return [DuePublication(user_id, publication_id) for user_id, publication_id in rows.all()]

    async def stalled_targets(self, before: datetime, limit: int) -> list[StalledTarget]:
        working = (TargetStatus.UPLOADING.value, TargetStatus.PUBLISHING.value)
        running = Publication.status == PublicationStatus.PUBLISHING.value
        statement = (
            select(
                Publication.user_id, PublicationTarget.publication_id, PublicationTarget.id, PublicationTarget.status
            )
            .join(Publication, Publication.id == PublicationTarget.publication_id)
            .where(
                or_(
                    and_(running, PublicationTarget.status.in_(working), PublicationTarget.last_attempt_at < before),
                    and_(
                        running,
                        PublicationTarget.status == TargetStatus.PENDING.value,
                        or_(
                            PublicationTarget.next_attempt_at < before,
                            and_(PublicationTarget.next_attempt_at.is_(None), PublicationTarget.updated_at < before),
                        ),
                    ),
                    and_(
                        PublicationTarget.status == TargetStatus.UNKNOWN.value,
                        PublicationTarget.reconcile_attempts < MAX_AUTO_RECONCILES,
                        PublicationTarget.updated_at < before,
                    ),
                )
            )
            .order_by(PublicationTarget.updated_at, PublicationTarget.id)
            .limit(limit)
        )
        rows = await self._session.execute(statement)
        return [
            StalledTarget(user_id, publication_id, target_id, TargetStatus(status))
            for user_id, publication_id, target_id, status in rows.all()
        ]

    async def reusable_renders(self, user_id: UUID, job_id: UUID, aspect: str) -> list[UUID]:
        statement = (
            select(PublicationTarget.state)
            .join(Publication, Publication.id == PublicationTarget.publication_id)
            .where(Publication.user_id == user_id, Publication.job_id == job_id, PublicationTarget.aspect == aspect)
            .order_by(PublicationTarget.created_at.desc())
            .limit(REUSE_SCAN_LIMIT)
        )
        found: list[UUID] = []
        for state in await self._session.scalars(statement):
            render: object = state.get("render")
            if not isinstance(render, dict):
                continue
            raw: object = cast("dict[str, object]", render).get("renderId")
            if not isinstance(raw, str):
                continue
            try:
                identifier = UUID(raw)
            except ValueError:
                continue
            if identifier not in found:
                found.append(identifier)
        return found

    async def accounts_by_ids(self, user_id: UUID, account_ids: Collection[UUID]) -> dict[UUID, ConnectedAccount]:
        if not account_ids:
            return {}
        statement = (
            select(ConnectedAccount)
            .where(ConnectedAccount.user_id == user_id, ConnectedAccount.id.in_(account_ids))
            .execution_options(**FRESH_ROWS)
        )
        return {account.id: account for account in await self._session.scalars(statement)}

    async def user_is_active(self, user_id: UUID) -> bool:
        statement = select(User.id).where(User.id == user_id, User.deleted_at.is_(None))
        return await self._session.scalar(statement) is not None

    async def open_publications(self, user_id: UUID) -> list[Publication]:
        open_statuses = (
            PublicationStatus.DRAFT.value,
            PublicationStatus.SCHEDULED.value,
            PublicationStatus.PUBLISHING.value,
        )
        statement = (
            select(Publication)
            .where(Publication.user_id == user_id, Publication.status.in_(open_statuses))
            .order_by(Publication.created_at, Publication.id)
            .execution_options(**FRESH_ROWS)
        )
        return list(await self._session.scalars(statement))

    async def publications_of_job(self, user_id: UUID, job_id: UUID) -> list[Publication]:
        statement = (
            select(Publication)
            .where(Publication.user_id == user_id, Publication.job_id == job_id)
            .order_by(Publication.created_at, Publication.id)
            .with_for_update()
            .execution_options(**FRESH_ROWS)
        )
        return list(await self._session.scalars(statement))

    async def delete_publication(self, user_id: UUID, publication_id: UUID) -> None:
        await self._session.execute(
            delete(Publication).where(Publication.id == publication_id, Publication.user_id == user_id)
        )
        await self._session.flush()
