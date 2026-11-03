from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.pagination import Cursor
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.media import Aspect
from motionile.modules.publishing.admin_repository import AdminPublishingStore, MonitorFilter, PlatformTotals
from motionile.modules.publishing.admin_schemas import (
    AdminPublicationItem,
    AdminPublicationView,
    AdminTargetView,
    PlatformStatistics,
    StatisticsView,
)
from motionile.modules.publishing.checkpoints import warning_codes
from motionile.modules.publishing.domain import (
    Platform,
    PublicationStatus,
    TargetResolution,
    TargetStatus,
)
from motionile.modules.publishing.exceptions import (
    PublicationNotFoundError,
    PublicationTargetNotFoundError,
    TargetNotReprocessableError,
)
from motionile.modules.publishing.models import Publication, PublicationTarget
from motionile.modules.publishing.ports import TargetDispatch
from motionile.modules.publishing.providers import ErrorClass
from motionile.modules.publishing.publication_repository import PublicationStore
from motionile.modules.publishing.publication_views import STAGE_KEY, summary_of
from motionile.modules.publishing.transitions import patch_target

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type AdminStoreFactory = Callable[[AsyncSession], AdminPublishingStore]
type StoreFactory = Callable[[AsyncSession], PublicationStore]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]


@dataclass(frozen=True, slots=True)
class MonitorListing:
    items: list[AdminPublicationItem]
    next_cursor: Cursor | None


def admin_target(target: PublicationTarget) -> AdminTargetView:
    stage = target.state.get(STAGE_KEY)
    return AdminTargetView(
        id=target.id,
        account_id=target.connected_account_id,
        platform=Platform(target.platform),
        aspect=Aspect(target.aspect),
        status=TargetStatus(target.status),
        stage=stage if isinstance(stage, str) else None,
        warnings=warning_codes(target.state),
        depends_on=list(target.depends_on),
        attempts=target.attempts,
        reconcile_attempts=target.reconcile_attempts,
        error_class=ErrorClass(target.error_class) if target.error_class is not None else None,
        last_error_code=target.last_error_code,
        last_error=target.last_error,
        external_post_id=target.external_post_id,
        external_url=target.external_url,
        next_attempt_at=target.next_attempt_at,
        last_attempt_at=target.last_attempt_at,
        unknown_since=target.unknown_since,
        resolution=TargetResolution(target.resolution) if target.resolution is not None else None,
        published_at=target.published_at,
        credits_reserved=target.credits_reserved,
        credits_charged=target.credits_charged,
    )


def success_rate(totals: PlatformTotals) -> float | None:
    decided = totals.published + totals.failed + totals.unknown
    return round(totals.published / decided, 4) if decided else None


class AdminPublishingService:
    def __init__(  # noqa: PLR0913, PLR0917
        self,
        transaction: Transaction,
        admin_store: AdminStoreFactory,
        store: StoreFactory,
        dispatch: TargetDispatch,
        clock: Clock,
        audit: AuditRecorder = record,
    ) -> None:
        self._transaction = transaction
        self._admin_store = admin_store
        self._store = store
        self._dispatch = dispatch
        self._clock = clock
        self._audit = audit

    async def list_publications(self, selection: MonitorFilter, cursor: Cursor | None, limit: int) -> MonitorListing:
        async with self._transaction() as session:
            store = self._admin_store(session)
            rows = await store.page(selection, cursor, limit)
            shown = rows[:limit]
            grouped = await store.targets_by_publication([row.id for row in shown])
        items = [self._item(row, grouped[row.id]) for row in shown]
        next_cursor = Cursor(shown[-1].created_at, shown[-1].id) if len(rows) > limit and shown else None
        return MonitorListing(items, next_cursor)

    async def get(self, publication_id: UUID) -> AdminPublicationView:
        async with self._transaction() as session:
            store = self._admin_store(session)
            publication = await store.get_publication(publication_id)
            if publication is None:
                raise PublicationNotFoundError
            targets = (await store.targets_by_publication([publication.id]))[publication.id]
        return AdminPublicationView(
            id=publication.id,
            user_id=publication.user_id,
            job_id=publication.job_id,
            status=PublicationStatus(publication.status),
            scheduled_at=publication.scheduled_at,
            timezone=publication.timezone,
            created_at=publication.created_at,
            started_at=publication.started_at,
            completed_at=publication.completed_at,
            cancelled_at=publication.cancelled_at,
            summary=summary_of(targets),
            targets=[admin_target(target) for target in targets],
        )

    async def reprocess(self, target_id: UUID, actor_id: UUID, context: AuditContext | None = None) -> AdminTargetView:
        async with self._transaction() as session:
            admin = self._admin_store(session)
            target = await admin.get_target(target_id)
            if target is None:
                raise PublicationTargetNotFoundError
            publication = await admin.get_publication(target.publication_id)
            if publication is None:
                raise PublicationNotFoundError
            store = self._store(session)
            status = TargetStatus(target.status)
            if status is TargetStatus.UNKNOWN:
                reset = await patch_target(
                    store, publication.user_id, target, {TargetStatus.UNKNOWN}, reconcile_attempts=0
                )
                self._dispatch.reconcile(session, publication.user_id, publication.id, target.id)
                target = reset or target
            elif (
                status in {TargetStatus.PENDING, TargetStatus.UPLOADING}
                and publication.status == PublicationStatus.PUBLISHING.value
            ):
                self._dispatch.run(session, publication.user_id, publication.id, target.id)
            else:
                raise TargetNotReprocessableError
            await self._audit(
                session,
                AuditEvent(
                    action="publishing.target_reprocessed",
                    actor_type=ActorType.ADMIN,
                    actor_user_id=actor_id,
                    target_type="publication_target",
                    target_id=str(target.id),
                    metadata={"platform": target.platform, "status": status.value},
                ),
                context,
            )
            return admin_target(target)

    async def statistics(self, days: int) -> StatisticsView:
        since = self._clock.now() - timedelta(days=days)
        async with self._transaction() as session:
            totals = await self._admin_store(session).totals(since)
        platforms = [
            PlatformStatistics(
                platform=Platform(item.platform),
                total=item.total,
                published=item.published,
                failed=item.failed,
                unknown=item.unknown,
                cancelled=item.cancelled,
                success_rate=success_rate(item),
                average_seconds_to_publish=round(item.seconds_to_publish, 1)
                if item.seconds_to_publish is not None
                else None,
                credits_charged=item.credits_charged,
                credits_uncollected=item.credits_uncollected,
            )
            for item in totals
        ]
        return StatisticsView(
            since=since,
            days=days,
            platforms=platforms,
            total_targets=sum(item.total for item in totals),
            total_credits_charged=sum(item.credits_charged for item in totals),
            total_credits_uncollected=sum(item.credits_uncollected for item in totals),
        )

    @staticmethod
    def _item(publication: Publication, targets: list[PublicationTarget]) -> AdminPublicationItem:
        return AdminPublicationItem(
            id=publication.id,
            user_id=publication.user_id,
            job_id=publication.job_id,
            status=PublicationStatus(publication.status),
            platforms=[Platform(target.platform) for target in targets],
            summary=summary_of(targets),
            created_at=publication.created_at,
            started_at=publication.started_at,
            completed_at=publication.completed_at,
        )
