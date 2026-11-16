from dataclasses import dataclass
from typing import Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.publishing.checkpoints import post_id_of, upload_handle_of
from motionile.modules.publishing.conclusion import Concluder
from motionile.modules.publishing.domain import (
    MAX_AUTO_RECONCILES,
    TargetResolution,
    TargetStatus,
)
from motionile.modules.publishing.exceptions import (
    AccountNeedsReconnectError,
    AccountNotConnectedError,
    AccountNotFoundError,
    AccountRefreshUnavailableError,
    CredentialsUnreadableError,
)
from motionile.modules.publishing.models import Publication, PublicationTarget
from motionile.modules.publishing.providers import (
    ErrorClass,
    PostState,
    Stage,
    StatusQuery,
    StatusResult,
)
from motionile.modules.publishing.publication_repository import PublicationStore
from motionile.modules.publishing.publication_support import announce
from motionile.modules.publishing.settlement import spend_change, target_spend
from motionile.modules.publishing.target_credits import RELEASED_VALUES
from motionile.modules.publishing.target_runner import MAX_ERROR_CHARS, STATUS_WINDOW, RunnerDeps, safe_code
from motionile.modules.publishing.transitions import move_target, patch_target

logger = structlog.get_logger(__name__)

FAILED_BY_PLATFORM: Final = "platform_reported_failed"
FAILED_MESSAGE: Final = "The platform reported that the post failed."


@dataclass(frozen=True, slots=True)
class Probe:
    result: StatusResult | None


class Reconciler:
    def __init__(self, deps: RunnerDeps, concluder: Concluder) -> None:
        self._deps = deps
        self._concluder = concluder

    async def run(self, user_id: UUID, publication_id: UUID, target_id: UUID) -> None:
        base = self._deps.base
        async with base.transaction() as session:
            store = base.store_factory(session)
            target = await store.get_target(user_id, target_id)
            if target is None or target.publication_id != publication_id or target.status != TargetStatus.UNKNOWN.value:
                return
        probe = await self._probe(user_id, target)
        await self._apply(user_id, publication_id, target_id, probe)

    async def _probe(self, user_id: UUID, target: PublicationTarget) -> Probe:
        base = self._deps.base
        try:
            loaded = await base.accounts.runtime_context(user_id, target.connected_account_id)
        except (
            AccountNeedsReconnectError,
            AccountNotConnectedError,
            AccountNotFoundError,
            AccountRefreshUnavailableError,
            CredentialsUnreadableError,
        ):
            return Probe(None)
        provider = base.accounts.provider_of(loaded)
        now = base.clock.now()
        started = target.last_attempt_at or target.unknown_since or now
        post_id = post_id_of(target.state)
        query = StatusQuery(
            window_start=started - STATUS_WINDOW,
            window_end=now,
            external_post_id=post_id or target.external_post_id,
            title=target.title,
            caption=target.caption,
            handle=upload_handle_of(target.state),
        )
        try:
            return Probe(await provider.fetch_status(loaded.context, query))
        except Exception as error:
            classified = provider.classify_error(error, Stage.FETCH_STATUS)
            if classified.error_class is ErrorClass.AUTH:
                await base.accounts.flag_failure(user_id, target.connected_account_id, safe_code(classified.code))
            return Probe(None)

    async def _apply(self, user_id: UUID, publication_id: UUID, target_id: UUID, probe: Probe) -> None:
        base = self._deps.base
        async with base.transaction() as session:
            store = base.store_factory(session)
            publication = await store.get_publication(user_id, publication_id, lock=True)
            target = await store.get_target(user_id, target_id, lock=True)
            if (
                publication is None
                or target is None
                or target.publication_id != publication.id
                or target.status != TargetStatus.UNKNOWN.value
            ):
                return
            attempts = target.reconcile_attempts + 1
            counted = target_spend(target)
            result = probe.result
            if result is not None and result.state is PostState.PUBLISHED:
                moved = await self._found(session, store, user_id, target, result, attempts)
            elif result is not None and result.state is PostState.FAILED:
                moved = await self._refused(session, store, user_id, target, result, attempts)
            else:
                await self._inconclusive(session, store, user_id, publication, target, attempts)
                return
            if moved is not None:
                await self._spent(session, publication.id, counted, moved)
                await self._concluder.conclude(session, user_id, publication, moved, from_reconcile=True)

    async def _spent(
        self, session: AsyncSession, publication_id: UUID, counted: int, target: PublicationTarget
    ) -> None:
        base = self._deps.base
        await base.settlement.changed(session, publication_id, spend_change(counted, target, base.clock.now()))

    async def _found(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        target: PublicationTarget,
        result: StatusResult,
        attempts: int,
    ) -> PublicationTarget | None:
        base = self._deps.base
        found = await move_target(
            store,
            user_id,
            target,
            TargetStatus.PUBLISHED,
            external_post_id=result.external_post_id or target.external_post_id,
            external_url=result.external_url,
            published_at=base.clock.now(),
            resolution=TargetResolution.FETCH_STATUS.value,
            reconcile_attempts=attempts,
            last_error=None,
            last_error_code=None,
            error_class=None,
        )
        if found is None:
            return None
        settlement = await base.credits.settle(session, user_id, found)
        return await patch_target(store, user_id, found, {TargetStatus.PUBLISHED}, **settlement.values(found)) or found

    async def _refused(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        target: PublicationTarget,
        result: StatusResult,
        attempts: int,
    ) -> PublicationTarget | None:
        await self._deps.base.credits.release(session, user_id, target)
        return await move_target(
            store,
            user_id,
            target,
            TargetStatus.FAILED,
            reconcile_attempts=attempts,
            last_error=(result.detail or FAILED_MESSAGE)[:MAX_ERROR_CHARS],
            last_error_code=FAILED_BY_PLATFORM,
            error_class=ErrorClass.REJECTED.value,
            **RELEASED_VALUES,
        )

    async def _inconclusive(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        attempts: int,
    ) -> None:
        base = self._deps.base
        waiting = await patch_target(store, user_id, target, {TargetStatus.UNKNOWN}, reconcile_attempts=attempts)
        updated = waiting or target
        if attempts < MAX_AUTO_RECONCILES:
            limits = await base.runtime.limits(session)
            base.dispatch.reconcile(session, user_id, publication.id, updated.id, delay=limits.reconcile_delay)
            announce(base, session, publication, "target.unknown", updated)
            return
        counted = target_spend(updated)
        await base.credits.release(session, user_id, updated)
        released = await patch_target(store, user_id, updated, {TargetStatus.UNKNOWN}, **RELEASED_VALUES)
        await self._spent(session, publication.id, counted, released or updated)
        await self._concluder.conclude(session, user_id, publication, released or updated, from_reconcile=True)
