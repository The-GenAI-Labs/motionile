from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.modules.audit import ActorType, AuditContext, AuditEvent, record
from motionile.modules.media import Aspect, RenderNotFoundError, RenditionFile
from motionile.modules.publishing.domain import GLOBAL_PUBLISHING_FLAG, Platform
from motionile.modules.publishing.models import ConnectedAccount, PlatformSpec, Publication, PublicationTarget
from motionile.modules.publishing.ports import (
    JobCatalog,
    PublicationFeed,
    PublicationMessage,
    PublishableJob,
    PublishMedia,
    TargetDispatch,
)
from motionile.modules.publishing.providers import PublisherProvider
from motionile.modules.publishing.publication_repository import PublicationStore
from motionile.modules.publishing.runtime import FlagGate, PublicationRuntime, PublishingLimits
from motionile.modules.publishing.service import LoadedAccount
from motionile.modules.publishing.settlement import PublicationSettlementHooks, publication_settlement_hooks
from motionile.modules.publishing.target_credits import TargetCredits
from motionile.modules.publishing.validation import MediaFacts

logger = structlog.get_logger(__name__)

type Transaction = Callable[[], AbstractAsyncContextManager[AsyncSession]]
type PublicationStoreFactory = Callable[[AsyncSession], PublicationStore]
type AuditRecorder = Callable[[AsyncSession, AuditEvent, AuditContext | None], Awaitable[UUID]]


class AccountPort(Protocol):
    async def runtime_context(self, user_id: UUID, account_id: UUID) -> LoadedAccount: ...

    def provider_of(self, loaded: LoadedAccount) -> PublisherProvider: ...

    async def flag_failure(self, user_id: UUID, account_id: UUID, code: str) -> None: ...


class RenderPricing(Protocol):
    async def extra_aspect_credits(self, session: AsyncSession, duration_ms: int | None) -> int: ...


@dataclass(frozen=True)
class PublicationDeps:
    transaction: Transaction
    store_factory: PublicationStoreFactory
    jobs: JobCatalog
    media: PublishMedia
    accounts: AccountPort
    credits: TargetCredits
    runtime: PublicationRuntime
    gate: FlagGate
    pricing: RenderPricing
    dispatch: TargetDispatch
    feed: PublicationFeed
    clock: Clock
    audit: AuditRecorder = record
    settlement: PublicationSettlementHooks = publication_settlement_hooks


@dataclass(frozen=True)
class Gathered:
    publication: Publication
    targets: list[PublicationTarget]
    specs: dict[str, PlatformSpec]
    accounts: dict[UUID, ConnectedAccount]
    available: dict[str, bool]
    job: PublishableJob
    files: list[RenditionFile]
    limits: PublishingLimits

    def file_for(self, aspect: str) -> RenditionFile | None:
        return next((file for file in self.files if file.aspect.value == aspect), None)

    def media_facts(self, target: PublicationTarget) -> MediaFacts:
        file = self.file_for(target.aspect)
        if file is not None:
            return MediaFacts(file.duration_ms, file.size_bytes)
        duration = self.job.duration_ms
        if duration is None:
            duration = next((item.duration_ms for item in self.files if item.duration_ms is not None), None)
        return MediaFacts(duration, None)

    def known_duration_ms(self) -> int | None:
        if self.job.duration_ms is not None:
            return self.job.duration_ms
        return next((file.duration_ms for file in self.files if file.duration_ms is not None), None)

    def render_owners(self) -> dict[str, UUID]:
        covered = {file.aspect.value for file in self.files}
        owners: dict[str, UUID] = {}
        for target in sorted(self.targets, key=lambda item: (item.created_at, str(item.id))):
            if target.aspect not in covered and target.aspect not in owners and target.rendition_id is None:
                owners[target.aspect] = target.id
        return owners


async def availability(
    deps: PublicationDeps, session: AsyncSession, store: PublicationStore, user_id: UUID, platform: str
) -> bool:
    spec = await store.get_spec(platform)
    if spec is None or not spec.is_enabled:
        return False
    for key in (GLOBAL_PUBLISHING_FLAG, Platform(platform).flag_key):
        if not await deps.gate.is_enabled(session, user_id, key):
            return False
    return True


async def known_renditions(  # noqa: PLR0913, PLR0917
    deps: PublicationDeps,
    session: AsyncSession,
    store: PublicationStore,
    user_id: UUID,
    job: PublishableJob,
    aspects: Sequence[str],
) -> list[RenditionFile]:
    files = await deps.media.renditions(session, user_id, job.render_id)
    covered = {file.aspect.value for file in files}
    for aspect in dict.fromkeys(aspects):
        if aspect in covered:
            continue
        for render_id in await store.reusable_renders(user_id, job.id, aspect):
            try:
                extra = await deps.media.renditions(session, user_id, render_id)
            except RenderNotFoundError:
                continue
            match = [file for file in extra if file.aspect is Aspect(aspect)]
            if match:
                files.extend(match)
                covered.add(aspect)
                break
    return files


async def gather(
    deps: PublicationDeps, session: AsyncSession, store: PublicationStore, user_id: UUID, publication: Publication
) -> Gathered:
    targets = await store.targets_of(user_id, publication.id)
    platforms = sorted({target.platform for target in targets})
    specs: dict[str, PlatformSpec] = {}
    available: dict[str, bool] = {}
    for platform in platforms:
        spec = await store.get_spec(platform)
        if spec is not None:
            specs[platform] = spec
        available[platform] = await availability(deps, session, store, user_id, platform)
    accounts = await store.accounts_by_ids(user_id, {target.connected_account_id for target in targets})
    job = await deps.jobs.publishable(session, user_id, publication.job_id)
    files = await known_renditions(deps, session, store, user_id, job, [target.aspect for target in targets])
    limits = await deps.runtime.limits(session)
    return Gathered(publication, targets, specs, accounts, available, job, files, limits)


def announce(  # noqa: PLR0913, PLR0917
    deps: PublicationDeps,
    session: AsyncSession,
    publication: Publication,
    kind: str,
    target: PublicationTarget | None = None,
    detail: dict[str, str | int | None] | None = None,
) -> None:
    deps.feed.emit(
        session,
        PublicationMessage(
            type=kind,
            publication_id=publication.id,
            publication_status=publication.status,
            at=deps.clock.now(),
            target_id=target.id if target is not None else None,
            target_status=target.status if target is not None else None,
            platform=target.platform if target is not None else None,
            detail=detail or {},
        ),
    )


async def audit_publication(  # noqa: PLR0913, PLR0917
    deps: PublicationDeps,
    session: AsyncSession,
    user_id: UUID,
    action: str,
    publication_id: UUID,
    metadata: dict[str, object],
    context: AuditContext | None,
) -> None:
    await deps.audit(
        session,
        AuditEvent(
            action=action,
            actor_type=ActorType.USER,
            actor_user_id=user_id,
            target_type="publication",
            target_id=str(publication_id),
            metadata=metadata,
        ),
        context,
    )
