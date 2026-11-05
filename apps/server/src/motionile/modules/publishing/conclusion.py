from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.modules.publishing.domain import (
    FINAL_PUBLICATION_STATUSES,
    MAX_AUTO_RECONCILES,
    Platform,
    PublicationStatus,
    TargetStatus,
)
from motionile.modules.publishing.models import Publication, PublicationTarget
from motionile.modules.publishing.ports import (
    FinishedSummary,
    PublicationFeed,
    PublicationMessage,
    PublicationNotifier,
    TargetDispatch,
    TargetOutcomeLine,
)
from motionile.modules.publishing.publication_repository import PublicationStore
from motionile.modules.publishing.publication_support import PublicationStoreFactory
from motionile.modules.publishing.settlement import PublicationSettlementHooks, publication_settlement_hooks
from motionile.modules.publishing.transitions import settle_publication

CLOSED_TARGET_STATUSES = frozenset({TargetStatus.PUBLISHED, TargetStatus.FAILED, TargetStatus.CANCELLED})


def dependency_closed(target: PublicationTarget) -> bool:
    status = TargetStatus(target.status)
    if status in CLOSED_TARGET_STATUSES:
        return True
    return status is TargetStatus.UNKNOWN and target.reconcile_attempts >= MAX_AUTO_RECONCILES


def reconciliation_pending(targets: list[PublicationTarget]) -> bool:
    return any(
        target.status == TargetStatus.UNKNOWN.value and target.reconcile_attempts < MAX_AUTO_RECONCILES
        for target in targets
    )


@dataclass(frozen=True, slots=True)
class Conclusion:
    publication: Publication
    targets: list[PublicationTarget]
    notified: bool


class Concluder:
    def __init__(  # noqa: PLR0913
        self,
        store_factory: PublicationStoreFactory,
        dispatch: TargetDispatch,
        feed: PublicationFeed,
        notifier: PublicationNotifier,
        clock: Clock,
        *,
        settlement: PublicationSettlementHooks = publication_settlement_hooks,
    ) -> None:
        self._settlement = settlement
        self._store_factory = store_factory
        self._dispatch = dispatch
        self._feed = feed
        self._notifier = notifier
        self._clock = clock

    async def conclude(
        self,
        session: AsyncSession,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        *,
        from_reconcile: bool = False,
    ) -> Conclusion:
        store: PublicationStore = self._store_factory(session)
        now = self._clock.now()
        before = publication.status
        targets = await store.targets_of(user_id, publication.id)
        settled = await settle_publication(session, store, user_id, publication, targets, now, hooks=self._settlement)
        if dependency_closed(target):
            for dependent in targets:
                if target.id in dependent.depends_on and dependent.status == TargetStatus.PENDING.value:
                    self._dispatch.run(session, user_id, settled.id, dependent.id)
        self._announce(session, settled, f"target.{target.status}", target)
        changed = settled.status != before
        final = PublicationStatus(settled.status) in FINAL_PUBLICATION_STATUSES
        notify = final and not reconciliation_pending(targets) and (changed or from_reconcile)
        if changed:
            self._announce(session, settled, f"publication.{settled.status}", None)
        if notify:
            await self._notifier.finished(session, user_id, summary_for(settled, targets))
        return Conclusion(settled, targets, notify)

    def _announce(
        self, session: AsyncSession, publication: Publication, kind: str, target: PublicationTarget | None
    ) -> None:
        self._feed.emit(
            session,
            PublicationMessage(
                type=kind,
                publication_id=publication.id,
                publication_status=publication.status,
                at=self._clock.now(),
                target_id=target.id if target is not None else None,
                target_status=target.status if target is not None else None,
                platform=target.platform if target is not None else None,
            ),
        )


def summary_for(publication: Publication, targets: list[PublicationTarget]) -> FinishedSummary:
    return FinishedSummary(
        publication_id=publication.id,
        status=publication.status,
        lines=tuple(
            TargetOutcomeLine(Platform(target.platform), target.status, target.external_url) for target in targets
        ),
    )
