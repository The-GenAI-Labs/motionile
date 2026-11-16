from collections.abc import Awaitable, Callable
from typing import Any, Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.errors import FieldError
from motionile.modules.audit import AuditContext
from motionile.modules.credits import InsufficientCreditsError
from motionile.modules.publishing.checkpoints import RENDER_KEY, RESERVE_GENERATION_KEY, CreditSplit
from motionile.modules.publishing.domain import (
    Platform,
    PublicationStatus,
    TargetResolution,
    TargetStatus,
)
from motionile.modules.publishing.exceptions import (
    PublicationInsufficientCreditsError,
    PublicationInvalidError,
    PublicationMaxCreditsExceededError,
    PublicationNotCancellableError,
    PublicationNotFoundError,
    PublicationNotPublishableError,
    PublicationTargetNotFoundError,
    TargetNotResolvableError,
    TargetNotRetryableError,
)
from motionile.modules.publishing.models import Publication, PublicationTarget
from motionile.modules.publishing.publication_repository import PublicationStore
from motionile.modules.publishing.publication_schemas import PublicationView, TargetResolveRequest, ValidationView
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.publication_support import (
    Gathered,
    PublicationDeps,
    announce,
    audit_publication,
    gather,
)
from motionile.modules.publishing.publication_views import publication_view
from motionile.modules.publishing.settlement import spend_change, target_spend
from motionile.modules.publishing.target_credits import RELEASED_VALUES
from motionile.modules.publishing.transitions import move_publication, move_target, patch_target, settle_publication
from motionile.modules.publishing.validation import SCHEDULE_LEAD

logger = structlog.get_logger(__name__)

type ReservationHook = Callable[[AsyncSession, UUID, int], Awaitable[None]]

RETAINED_STATE_KEYS: Final = frozenset({RENDER_KEY, RESERVE_GENERATION_KEY})
RETRYABLE_PUBLICATION_STATUSES: Final = frozenset(
    {PublicationStatus.PUBLISHING, PublicationStatus.FAILED, PublicationStatus.PARTIALLY_FAILED}
)
RESETTABLE_FIELDS: Final[dict[str, Any]] = {
    "attempts": 0,
    "reconcile_attempts": 0,
    "last_error": None,
    "last_error_code": None,
    "error_class": None,
    "next_attempt_at": None,
    "last_attempt_at": None,
    "unknown_since": None,
    "external_post_id": None,
    "external_url": None,
    "credits_charged": 0,
}


def invalid_errors(report: ValidationView) -> list[FieldError]:
    errors = [
        FieldError(field=issue.field or "publication", message=issue.message, type=issue.code)
        for issue in report.issues
    ]
    for target in report.targets:
        errors.extend(
            FieldError(
                field=f"targets.{target.target_id}.{issue.field}" if issue.field else f"targets.{target.target_id}",
                message=issue.message,
                type=issue.code,
            )
            for issue in target.issues
            if issue.severity == "error"
        )
    return errors


class PublishFlow:
    def __init__(self, deps: PublicationDeps, publications: PublicationsService) -> None:
        self._deps = deps
        self._publications = publications

    async def publish(
        self,
        user_id: UUID,
        publication_id: UUID,
        context: AuditContext | None = None,
        *,
        max_credits: int | None = None,
        on_reserved: ReservationHook | None = None,
    ) -> PublicationView:
        pre = await self._publications.gathered(user_id, publication_id)
        if pre.publication.status != PublicationStatus.DRAFT.value:
            raise PublicationNotPublishableError
        live = await self._publications.live_limits(user_id, pre)
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await self._lock(store, user_id, publication_id)
            if publication.status != PublicationStatus.DRAFT.value:
                raise PublicationNotPublishableError
            gathered = await gather(self._deps, session, store, user_id, publication)
            report = self._publications.report(gathered, live)
            if not report.valid:
                raise PublicationInvalidError(errors=invalid_errors(report))
            now = self._deps.clock.now()
            later = publication.scheduled_at is not None and publication.scheduled_at > now + SCHEDULE_LEAD
            amounts = await self._publications.amounts(session, gathered)
            required = sum(amounts.held(target.id) for target in gathered.targets)
            if max_credits is not None and required > max_credits:
                raise PublicationMaxCreditsExceededError(estimate=required, max_credits=max_credits)
            available = await self._deps.credits.available(session, user_id)
            if available < required:
                raise PublicationInsufficientCreditsError(available=available, required=required)
            ttl = self._deps.credits.reservation_ttl(publication.scheduled_at if later else None)
            targets: list[PublicationTarget] = []
            for target in gathered.targets:
                try:
                    hold = await self._deps.credits.hold(
                        session, user_id, target.id, target.state, amounts.split(target.id), ttl
                    )
                except InsufficientCreditsError as error:
                    raise PublicationInsufficientCreditsError(available=error.available, required=required) from None
                updated = await patch_target(
                    store, user_id, target, {TargetStatus.PENDING}, **hold.values(amounts.held(target.id))
                )
                targets.append(updated or target)
            if on_reserved is not None:
                await on_reserved(session, publication.id, required)
            if later:
                moved = await move_publication(
                    session,
                    store,
                    user_id,
                    publication,
                    PublicationStatus.SCHEDULED,
                    now,
                    hooks=self._deps.settlement,
                    scheduled_at=publication.scheduled_at,
                )
                kind = "publication.scheduled"
            else:
                moved = await move_publication(
                    session, store, user_id, publication, PublicationStatus.PUBLISHING, now, hooks=self._deps.settlement
                )
                kind = "publication.publishing"
                self._start(session, user_id, moved or publication, targets)
            publication = moved or publication
            await audit_publication(
                self._deps,
                session,
                user_id,
                kind,
                publication.id,
                {"targets": len(targets), "credits": required},
                context,
            )
            announce(self._deps, session, publication, kind)
            return publication_view(publication, targets, gathered.accounts)

    async def cancel(self, user_id: UUID, publication_id: UUID, context: AuditContext | None = None) -> PublicationView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await self._lock(store, user_id, publication_id)
            if publication.status not in {PublicationStatus.DRAFT.value, PublicationStatus.SCHEDULED.value}:
                raise PublicationNotCancellableError
            return await self.cancel_locked(session, store, user_id, publication, context)

    async def cancel_pending(
        self, session: AsyncSession, store: PublicationStore, user_id: UUID, publication: Publication
    ) -> Publication:
        for target in await store.targets_of(user_id, publication.id):
            if target.status == TargetStatus.PENDING.value:
                await self._deps.credits.release(session, user_id, target)
                await move_target(store, user_id, target, TargetStatus.CANCELLED, **RELEASED_VALUES)
        targets = await store.targets_of(user_id, publication.id)
        settled = await settle_publication(
            session, store, user_id, publication, targets, self._deps.clock.now(), hooks=self._deps.settlement
        )
        announce(self._deps, session, settled, f"publication.{settled.status}")
        return settled

    async def cancel_locked(
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        context: AuditContext | None,
    ) -> PublicationView:
        now = self._deps.clock.now()
        targets = await store.targets_of(user_id, publication.id)
        settled: list[PublicationTarget] = []
        for target in targets:
            if target.status != TargetStatus.PENDING.value:
                settled.append(target)
                continue
            await self._deps.credits.release(session, user_id, target)
            cancelled = await move_target(store, user_id, target, TargetStatus.CANCELLED, **RELEASED_VALUES)
            settled.append(cancelled or target)
        moved = await move_publication(
            session, store, user_id, publication, PublicationStatus.CANCELLED, now, hooks=self._deps.settlement
        )
        publication = moved or publication
        accounts = await store.accounts_by_ids(user_id, {target.connected_account_id for target in settled})
        await audit_publication(self._deps, session, user_id, "publication.cancelled", publication.id, {}, context)
        announce(self._deps, session, publication, "publication.cancelled")
        return publication_view(publication, settled, accounts)

    async def retry_target(
        self, user_id: UUID, publication_id: UUID, target_id: UUID, context: AuditContext | None = None
    ) -> PublicationView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await self._lock(store, user_id, publication_id)
            target = await self._lock_target(store, user_id, publication, target_id)
            if target.status != TargetStatus.FAILED.value:
                raise TargetNotRetryableError
            return await self._requeue(session, store, user_id, publication, target, None, context)

    async def resolve_target(
        self,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        request: TargetResolveRequest,
        context: AuditContext | None = None,
    ) -> PublicationView:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await self._lock(store, user_id, publication_id)
            target = await self._lock_target(store, user_id, publication, target_id)
            if target.status != TargetStatus.UNKNOWN.value:
                raise TargetNotResolvableError
            if request.outcome == "retry":
                return await self._requeue(
                    session, store, user_id, publication, target, TargetResolution.USER_RETRIED, context
                )
            return await self._mark_published(session, store, user_id, publication, target, request, context)

    async def start_scheduled(self, user_id: UUID, publication_id: UUID) -> bool:
        async with self._deps.transaction() as session:
            store = self._deps.store_factory(session)
            publication = await store.get_publication(user_id, publication_id, lock=True)
            now = self._deps.clock.now()
            if (
                publication is None
                or publication.status != PublicationStatus.SCHEDULED.value
                or publication.scheduled_at is None
                or publication.scheduled_at > now
            ):
                return False
            if not await store.user_is_active(user_id):
                await self.cancel_locked(session, store, user_id, publication, None)
                return False
            targets = await store.targets_of(user_id, publication.id)
            runnable: list[PublicationTarget] = []
            for target in targets:
                ensured = await self._deps.credits.ensure(session, user_id, target)
                if ensured.ok:
                    if ensured.hold is not None:
                        refreshed = await patch_target(
                            store,
                            user_id,
                            target,
                            {TargetStatus.PENDING},
                            **ensured.hold.values(target.credits_reserved),
                        )
                        target = refreshed or target  # noqa: PLW2901
                    runnable.append(target)
                    continue
                failed = await move_target(
                    store,
                    user_id,
                    target,
                    TargetStatus.FAILED,
                    last_error="The wallet no longer holds the credits reserved for this target.",
                    last_error_code="insufficient_credits",
                    **RELEASED_VALUES,
                )
                announce(self._deps, session, publication, "target.failed", failed or target)
            moved = await move_publication(
                session, store, user_id, publication, PublicationStatus.PUBLISHING, now, hooks=self._deps.settlement
            )
            publication = moved or publication
            self._start(session, user_id, publication, runnable)
            if not runnable:
                refreshed = await store.targets_of(user_id, publication.id)
                publication = await settle_publication(
                    session, store, user_id, publication, refreshed, now, hooks=self._deps.settlement
                )
            announce(self._deps, session, publication, "publication.publishing")
            return True

    def _start(
        self, session: AsyncSession, user_id: UUID, publication: Publication, targets: list[PublicationTarget]
    ) -> None:
        for target in targets:
            if not target.depends_on:
                self._deps.dispatch.run(session, user_id, publication.id, target.id)

    async def _requeue(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        resolution: TargetResolution | None,
        context: AuditContext | None,
    ) -> PublicationView:
        if PublicationStatus(publication.status) not in RETRYABLE_PUBLICATION_STATUSES:
            raise TargetNotRetryableError
        gathered = await gather(self._deps, session, store, user_id, publication)
        report = self._publications.report(gathered, {})
        check = next((item for item in report.targets if item.target_id == target.id), None)
        if check is not None and not check.valid:
            raise PublicationInvalidError(errors=invalid_errors(report))
        split = await self._requeue_split(session, gathered, target)
        counted = target_spend(target)
        await self._deps.credits.release(session, user_id, target)
        available = await self._deps.credits.available(session, user_id)
        if available < split.total:
            raise PublicationInsufficientCreditsError(available=available, required=split.total)
        kept = {key: value for key, value in target.state.items() if key in RETAINED_STATE_KEYS}
        try:
            hold = await self._deps.credits.hold(
                session, user_id, target.id, kept, split, self._deps.credits.reservation_ttl(None)
            )
        except InsufficientCreditsError as error:
            raise PublicationInsufficientCreditsError(available=error.available, required=split.total) from None
        now = self._deps.clock.now()
        updated = await move_target(
            store,
            user_id,
            target,
            TargetStatus.PENDING,
            resolution=resolution.value if resolution is not None else None,
            **{**RESETTABLE_FIELDS, **hold.values(split.total)},
        )
        if updated is None:
            raise TargetNotRetryableError
        await self._deps.settlement.changed(session, publication.id, spend_change(counted, updated, now))
        moved = publication
        if PublicationStatus(publication.status) is not PublicationStatus.PUBLISHING:
            moved = (
                await move_publication(
                    session, store, user_id, publication, PublicationStatus.PUBLISHING, now, hooks=self._deps.settlement
                )
                or publication
            )
        self._deps.dispatch.run(session, user_id, moved.id, updated.id)
        announce(self._deps, session, moved, "target.requeued", updated)
        await audit_publication(
            self._deps,
            session,
            user_id,
            "publication.target_retried",
            moved.id,
            {"targetId": str(updated.id), "platform": updated.platform},
            context,
        )
        targets = await store.targets_of(user_id, moved.id)
        accounts = await store.accounts_by_ids(user_id, {item.connected_account_id for item in targets})
        return publication_view(moved, targets, accounts)

    async def _requeue_split(self, session: AsyncSession, gathered: Gathered, target: PublicationTarget) -> CreditSplit:
        prices = await self._deps.runtime.credits_for(session, [Platform(target.platform)])
        needs_render = gathered.file_for(target.aspect) is None and target.rendition_id is None
        extra = (
            await self._deps.pricing.extra_aspect_credits(session, gathered.known_duration_ms()) if needs_render else 0
        )
        return CreditSplit(prices[Platform(target.platform)], extra)

    async def _mark_published(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        request: TargetResolveRequest,
        context: AuditContext | None,
    ) -> PublicationView:
        now = self._deps.clock.now()
        counted = target_spend(target)
        updated = await move_target(
            store,
            user_id,
            target,
            TargetStatus.PUBLISHED,
            external_url=request.url,
            published_at=now,
            resolution=TargetResolution.USER_MARKED_PUBLISHED.value,
            last_error=None,
            last_error_code=None,
            error_class=None,
        )
        if updated is None:
            raise TargetNotResolvableError
        settlement = await self._deps.credits.settle(session, user_id, updated)
        updated = (
            await patch_target(store, user_id, updated, {TargetStatus.PUBLISHED}, **settlement.values(updated))
            or updated
        )
        await self._deps.settlement.changed(session, publication.id, spend_change(counted, updated, now))
        targets = await store.targets_of(user_id, publication.id)
        publication = await settle_publication(
            session, store, user_id, publication, targets, now, hooks=self._deps.settlement
        )
        announce(self._deps, session, publication, "target.published", updated)
        await audit_publication(
            self._deps,
            session,
            user_id,
            "publication.target_resolved",
            publication.id,
            {"targetId": str(updated.id), "platform": updated.platform},
            context,
        )
        accounts = await store.accounts_by_ids(user_id, {item.connected_account_id for item in targets})
        return publication_view(publication, targets, accounts)

    @staticmethod
    async def _lock(store: PublicationStore, user_id: UUID, publication_id: UUID) -> Publication:
        publication = await store.get_publication(user_id, publication_id, lock=True)
        if publication is None:
            raise PublicationNotFoundError
        return publication

    @staticmethod
    async def _lock_target(
        store: PublicationStore, user_id: UUID, publication: Publication, target_id: UUID
    ) -> PublicationTarget:
        target = await store.get_target(user_id, target_id, lock=True)
        if target is None or target.publication_id != publication.id:
            raise PublicationTargetNotFoundError
        return target
