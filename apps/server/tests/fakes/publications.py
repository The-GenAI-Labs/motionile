from collections import deque
from collections.abc import AsyncIterator, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncSession
from tests.fakes.credits import FakeAudit, FakeCreditsStore
from tests.fakes.publishing import (
    EPOCH,
    USER,
    InMemoryPublishingStore,
    PublishingHarness,
    PublishingWorld,
    make_harness,
    make_spec,
)
from tests.fakes.settings import make_settings

from motionile.core.clock import FrozenClock
from motionile.core.db import after_commit
from motionile.core.ids import new_id
from motionile.core.pagination import Cursor
from motionile.modules.credits import CreditsService, GrantCommand
from motionile.modules.media import Aspect, RenderNotFoundError, RenditionFile
from motionile.modules.publishing.admin_repository import MonitorFilter, PlatformTotals
from motionile.modules.publishing.checkpoints import render_id_of, uncollected_of
from motionile.modules.publishing.conclusion import Concluder
from motionile.modules.publishing.domain import (
    MAX_AUTO_RECONCILES,
    Platform,
    PublicationStatus,
    TargetStatus,
)
from motionile.modules.publishing.exceptions import JobNotPublishableError, PublicationJobNotFoundError
from motionile.modules.publishing.models import (
    AccountCredential,
    ConnectedAccount,
    Publication,
    PublicationTarget,
)
from motionile.modules.publishing.ports import (
    Admission,
    FinishedSummary,
    MediaBundle,
    PublicationMessage,
    PublishableJob,
    RenderOutcome,
    ThrottleLimits,
)
from motionile.modules.publishing.providers import MediaSource, TokenSet
from motionile.modules.publishing.publication_repository import DuePublication, StalledTarget
from motionile.modules.publishing.publication_service import PublicationsService
from motionile.modules.publishing.publication_support import PublicationDeps
from motionile.modules.publishing.publish_flow import PublishFlow
from motionile.modules.publishing.reconciler import Reconciler
from motionile.modules.publishing.runtime import PublishingLimits
from motionile.modules.publishing.scheduler import STALL_AFTER, Dispatcher
from motionile.modules.publishing.settlement import PublicationSettlementHooks
from motionile.modules.publishing.target_credits import TargetCredits
from motionile.modules.publishing.target_runner import RunnerDeps, TargetRunner

OTHER_USER = UUID("01939a5e-0000-7000-8000-0000000000d2")
JOB_DURATION_MS = 60_000
VIDEO_BYTES = 12_000_000
LIMITS = PublishingLimits(
    max_attempts=3,
    retry_backoff=timedelta(seconds=30),
    reconcile_delay=timedelta(seconds=300),
    max_schedule=timedelta(days=30),
    scheduler_enabled=True,
)
PLATFORM_CREDITS = dict.fromkeys(Platform, 0)


@dataclass
class PublicationsWorld(PublishingWorld):
    clock: FrozenClock = field(default_factory=lambda: FrozenClock(EPOCH))
    publications: dict[UUID, Publication] = field(default_factory=dict[UUID, Publication])
    targets: dict[UUID, PublicationTarget] = field(default_factory=dict[UUID, PublicationTarget])
    deleted_users: set[UUID] = field(default_factory=set[UUID])

    def publication_store(self, session: AsyncSession) -> "InMemoryPublicationStore":
        return InMemoryPublicationStore(self, session)


class InMemoryPublicationStore(InMemoryPublishingStore):
    def __init__(self, world: PublicationsWorld, session: AsyncSession | None = None) -> None:
        super().__init__(world, session)
        self._w = world

    def _owned(self, user_id: UUID, publication_id: UUID) -> Publication | None:
        publication = self._w.publications.get(publication_id)
        return publication if publication is not None and publication.user_id == user_id else None

    def _stamp(self) -> datetime:
        return self._w.clock.now()

    async def add_publication(self, publication: Publication, targets: Sequence[PublicationTarget]) -> None:
        publication.created_at = self._stamp()
        publication.updated_at = publication.created_at
        self._w.publications[publication.id] = publication
        await self.add_targets(targets)

    async def add_targets(self, targets: Sequence[PublicationTarget]) -> None:
        for target in targets:
            target.created_at = self._stamp()
            target.updated_at = target.created_at
            self._w.targets[target.id] = target

    async def remove_targets(self, publication_id: UUID, target_ids: Collection[UUID]) -> None:
        for target_id in list(target_ids):
            target = self._w.targets.get(target_id)
            if target is not None and target.publication_id == publication_id:
                del self._w.targets[target_id]

    async def get_publication(self, user_id: UUID, publication_id: UUID, *, lock: bool = False) -> Publication | None:
        del lock
        return self._owned(user_id, publication_id)

    async def targets_of(self, user_id: UUID, publication_id: UUID) -> list[PublicationTarget]:
        if self._owned(user_id, publication_id) is None:
            return []
        rows = [t for t in self._w.targets.values() if t.publication_id == publication_id]
        return sorted(rows, key=lambda target: (target.created_at, str(target.id)))

    async def targets_for(
        self, user_id: UUID, publication_ids: Collection[UUID]
    ) -> dict[UUID, list[PublicationTarget]]:
        return {identifier: await self.targets_of(user_id, identifier) for identifier in publication_ids}

    async def get_target(self, user_id: UUID, target_id: UUID, *, lock: bool = False) -> PublicationTarget | None:
        del lock
        target = self._w.targets.get(target_id)
        if target is None or self._owned(user_id, target.publication_id) is None:
            return None
        return target

    async def page_publications(
        self,
        user_id: UUID,
        cursor: Cursor | None,
        limit: int,
        *,
        status: PublicationStatus | None,
        job_id: UUID | None,
    ) -> list[Publication]:
        rows = [p for p in self._w.publications.values() if p.user_id == user_id]
        if status is not None:
            rows = [p for p in rows if p.status == status.value]
        if job_id is not None:
            rows = [p for p in rows if p.job_id == job_id]
        rows.sort(key=lambda p: (p.created_at, p.id), reverse=True)
        if cursor is not None:
            rows = [p for p in rows if (p.created_at, p.id) < (cursor.created_at, cursor.id)]
        return rows[: limit + 1]

    async def save_publication(self, publication: Publication) -> None:
        publication.updated_at = self._stamp()

    async def save_target(self, target: PublicationTarget) -> None:
        target.updated_at = self._stamp()

    async def update_publication(
        self,
        user_id: UUID,
        publication_id: UUID,
        expected: Collection[PublicationStatus],
        values: Mapping[str, Any],
    ) -> Publication | None:
        publication = self._owned(user_id, publication_id)
        if publication is None or publication.status not in {status.value for status in expected}:
            return None
        for name, value in values.items():
            setattr(publication, name, value)
        publication.updated_at = self._stamp()
        return publication

    async def update_target(
        self, user_id: UUID, target_id: UUID, expected: Collection[TargetStatus], values: Mapping[str, Any]
    ) -> PublicationTarget | None:
        target = await self.get_target(user_id, target_id)
        if target is None or target.status not in {status.value for status in expected}:
            return None
        for name, value in values.items():
            setattr(target, name, value)
        target.updated_at = self._stamp()
        return target

    async def due_scheduled(self, now: datetime, limit: int) -> list[DuePublication]:
        due = [
            p
            for p in self._w.publications.values()
            if p.status == PublicationStatus.SCHEDULED.value
            and p.scheduled_at is not None
            and p.scheduled_at <= now
            and p.user_id not in self._w.deleted_users
        ]
        due.sort(key=lambda p: (p.scheduled_at or now, p.id))
        return [DuePublication(p.user_id, p.id) for p in due[:limit]]

    async def stalled_targets(self, before: datetime, limit: int) -> list[StalledTarget]:
        stalled: list[StalledTarget] = []
        for target in self._w.targets.values():
            publication = self._w.publications[target.publication_id]
            running = publication.status == PublicationStatus.PUBLISHING.value
            status = TargetStatus(target.status)
            late_work = status in {TargetStatus.UPLOADING, TargetStatus.PUBLISHING} and (
                target.last_attempt_at is not None and target.last_attempt_at < before
            )
            idle = target.next_attempt_at is None and target.updated_at < before
            late_wait = status is TargetStatus.PENDING and (
                idle or (target.next_attempt_at is not None and target.next_attempt_at < before)
            )
            late_unknown = (
                status is TargetStatus.UNKNOWN
                and target.reconcile_attempts < MAX_AUTO_RECONCILES
                and target.updated_at < before
            )
            if (running and (late_work or late_wait)) or late_unknown:
                stalled.append(StalledTarget(publication.user_id, publication.id, target.id, status))
        return stalled[:limit]

    async def reusable_renders(self, user_id: UUID, job_id: UUID, aspect: str) -> list[UUID]:
        found: list[UUID] = []
        rows = sorted(self._w.targets.values(), key=lambda target: target.created_at, reverse=True)
        for target in rows:
            publication = self._w.publications[target.publication_id]
            if publication.user_id != user_id or publication.job_id != job_id or target.aspect != aspect:
                continue
            render_id = render_id_of(target.state)
            if render_id is not None and render_id not in found:
                found.append(render_id)
        return found

    async def user_is_active(self, user_id: UUID) -> bool:
        return user_id not in self._w.deleted_users

    async def open_publications(self, user_id: UUID) -> list[Publication]:
        wanted = {"draft", "scheduled", "publishing"}
        rows = [p for p in self._w.publications.values() if p.user_id == user_id and p.status in wanted]
        return sorted(rows, key=lambda p: (p.created_at, p.id))

    async def publications_of_job(self, user_id: UUID, job_id: UUID) -> list[Publication]:
        rows = [p for p in self._w.publications.values() if p.user_id == user_id and p.job_id == job_id]
        return sorted(rows, key=lambda p: (p.created_at, p.id))

    async def delete_publication(self, user_id: UUID, publication_id: UUID) -> None:
        if self._owned(user_id, publication_id) is None:
            return
        del self._w.publications[publication_id]
        for target_id in [t.id for t in self._w.targets.values() if t.publication_id == publication_id]:
            del self._w.targets[target_id]

    async def accounts_by_ids(self, user_id: UUID, account_ids: Collection[UUID]) -> dict[UUID, ConnectedAccount]:
        return {
            account_id: account
            for account_id, account in self._w.accounts.items()
            if account_id in set(account_ids) and account.user_id == user_id
        }


class InMemoryAdminStore:
    def __init__(self, world: PublicationsWorld) -> None:
        self._w = world

    async def page(self, selection: MonitorFilter, cursor: Cursor | None, limit: int) -> list[Publication]:
        rows = list(self._w.publications.values())
        if selection.status is not None:
            rows = [p for p in rows if p.status == selection.status.value]
        if selection.user_id is not None:
            rows = [p for p in rows if p.user_id == selection.user_id]
        for publication in list(rows):
            targets = [t for t in self._w.targets.values() if t.publication_id == publication.id]
            if (selection.platform is not None and all(t.platform != selection.platform for t in targets)) or (
                selection.problem is not None and all(t.status != selection.problem for t in targets)
            ):
                rows.remove(publication)
        rows.sort(key=lambda p: (p.created_at, p.id), reverse=True)
        if cursor is not None:
            rows = [p for p in rows if (p.created_at, p.id) < (cursor.created_at, cursor.id)]
        return rows[: limit + 1]

    async def targets_by_publication(self, publication_ids: list[UUID]) -> dict[UUID, list[PublicationTarget]]:
        return {
            identifier: sorted(
                (t for t in self._w.targets.values() if t.publication_id == identifier),
                key=lambda target: (target.created_at, str(target.id)),
            )
            for identifier in publication_ids
        }

    async def get_publication(self, publication_id: UUID) -> Publication | None:
        return self._w.publications.get(publication_id)

    async def get_target(self, target_id: UUID) -> PublicationTarget | None:
        return self._w.targets.get(target_id)

    async def owner_of(self, publication_id: UUID) -> UUID | None:
        publication = self._w.publications.get(publication_id)
        return publication.user_id if publication is not None else None

    async def totals(self, since: datetime) -> list[PlatformTotals]:
        by_platform: dict[str, list[PublicationTarget]] = {}
        for target in self._w.targets.values():
            if target.created_at >= since:
                by_platform.setdefault(target.platform, []).append(target)
        totals: list[PlatformTotals] = []
        for platform, rows in sorted(by_platform.items()):
            spans: list[float] = []
            for row in rows:
                began = self._w.publications[row.publication_id].started_at
                if row.published_at is not None and began is not None:
                    spans.append((row.published_at - began).total_seconds())
            totals.append(
                PlatformTotals(
                    platform=platform,
                    total=len(rows),
                    published=sum(1 for t in rows if t.status == "published"),
                    failed=sum(1 for t in rows if t.status == "failed"),
                    unknown=sum(1 for t in rows if t.status == "unknown"),
                    cancelled=sum(1 for t in rows if t.status == "cancelled"),
                    seconds_to_publish=sum(spans) / len(spans) if spans else None,
                    credits_charged=sum(t.credits_charged for t in rows),
                    credits_uncollected=sum(uncollected_of(t.state) for t in rows),
                )
            )
        return totals


class BytesStream:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def open(self, offset: int = 0) -> AsyncIterator[bytes]:
        yield self._data[offset:]


@dataclass
class FakeRender:
    owner: UUID
    files: list[RenditionFile]
    outcome: RenderOutcome


class FakeMedia:
    def __init__(self) -> None:
        self.renders: dict[UUID, FakeRender] = {}
        self.started: list[tuple[UUID, Aspect]] = []
        self.pull_ttls: list[timedelta | None] = []
        self.refuse_variant: Exception | None = None

    def file(self, render_id: UUID, aspect: Aspect, *, duration_ms: int = JOB_DURATION_MS) -> RenditionFile:
        width, height = {"16:9": (1920, 1080), "9:16": (1080, 1920), "1:1": (1080, 1080)}[aspect.value]
        identifier = new_id()
        return RenditionFile(
            rendition_id=identifier,
            render_id=render_id,
            aspect=aspect,
            width=width,
            height=height,
            duration_ms=duration_ms,
            storage_key=f"media/u/x/{identifier}.mp4",
            size_bytes=VIDEO_BYTES,
            content_type="video/mp4",
            burned_in_subtitles=False,
            poster_key=f"media/u/x/{identifier}.jpg",
            poster_size_bytes=2_000,
            poster_content_type="image/jpeg",
            subtitles_srt_key=f"media/u/x/{render_id}.srt",
        )

    def add_render(self, owner: UUID, aspects: tuple[Aspect, ...], duration_ms: int = JOB_DURATION_MS) -> UUID:
        render_id = new_id()
        self.renders[render_id] = FakeRender(
            owner, [self.file(render_id, aspect, duration_ms=duration_ms) for aspect in aspects], RenderOutcome.READY
        )
        return render_id

    def finish(self, render_id: UUID, aspect: Aspect) -> None:
        render = self.renders[render_id]
        render.files = [self.file(render_id, aspect)]
        render.outcome = RenderOutcome.READY

    def fail(self, render_id: UUID) -> None:
        self.renders[render_id].outcome = RenderOutcome.FAILED

    async def renditions(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> list[RenditionFile]:
        del session
        render = self.renders.get(render_id)
        if render is None or render.owner != user_id:
            raise RenderNotFoundError
        return list(render.files) if render.outcome is RenderOutcome.READY else []

    async def start_aspect_render(self, session: AsyncSession, user_id: UUID, render_id: UUID, aspect: Aspect) -> UUID:
        del session
        if self.refuse_variant is not None:
            raise self.refuse_variant
        source = self.renders.get(render_id)
        if source is None or source.owner != user_id:
            raise RenderNotFoundError
        started = new_id()
        self.renders[started] = FakeRender(user_id, [], RenderOutcome.PENDING)
        self.started.append((started, aspect))
        return started

    async def render_outcome(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> RenderOutcome:
        del session
        render = self.renders.get(render_id)
        if render is None or render.owner != user_id:
            return RenderOutcome.FAILED
        return render.outcome

    async def bundle(
        self, user_id: UUID, file: RenditionFile, *, pull_ttl: timedelta | None, with_video: bool
    ) -> MediaBundle:
        del user_id
        self.pull_ttls.append(pull_ttl)
        video = (
            MediaSource(
                content_type=file.content_type,
                size_bytes=file.size_bytes,
                stream=BytesStream(b"video"),
                signed_url=f"https://cdn.example/signed/{file.storage_key}" if pull_ttl is not None else None,
                duration_ms=file.duration_ms,
                width=file.width,
                height=file.height,
            )
            if with_video
            else None
        )
        thumbnail = (
            MediaSource("image/jpeg", file.poster_size_bytes, stream=BytesStream(b"poster"))
            if file.poster_key
            else None
        )
        return MediaBundle(video=video, thumbnail=thumbnail, subtitles=b"1\n" if with_video else None)


class FakeJobs:
    def __init__(self) -> None:
        self.jobs: dict[UUID, tuple[UUID, PublishableJob | None]] = {}

    def add(self, owner: UUID, job: PublishableJob | None, job_id: UUID | None = None) -> UUID:
        identifier = job.id if job is not None else (job_id or new_id())
        self.jobs[identifier] = (owner, job)
        return identifier

    async def publishable(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> PublishableJob:
        del session
        entry = self.jobs.get(job_id)
        if entry is None or entry[0] != user_id:
            raise PublicationJobNotFoundError
        if entry[1] is None:
            raise JobNotPublishableError
        return entry[1]


class FakeShares:
    def __init__(self) -> None:
        self.calls: list[tuple[UUID, bool]] = []
        self.refuse: Exception | None = None

    async def ensure(self, session: AsyncSession, user_id: UUID, job_id: UUID, *, allow_indexing: bool) -> str:
        del session, user_id
        if self.refuse is not None:
            raise self.refuse
        self.calls.append((job_id, allow_indexing))
        return f"https://motionile.test/v/share-{str(job_id)[-6:]}"


class FakeNotifier:
    def __init__(self) -> None:
        self.finished_summaries: list[FinishedSummary] = []

    async def finished(self, session: AsyncSession, user_id: UUID, summary: FinishedSummary) -> None:
        del session, user_id
        self.finished_summaries.append(summary)


class FakeThrottle:
    def __init__(self) -> None:
        self.denials: deque[timedelta] = deque()
        self.calls: list[tuple[Platform, UUID, ThrottleLimits]] = []

    async def admit(self, platform: Platform, account_id: UUID, limits: ThrottleLimits) -> Admission:
        self.calls.append((platform, account_id, limits))
        if self.denials:
            return Admission(allowed=False, wait=self.denials.popleft())
        return Admission(allowed=True)


@dataclass(frozen=True)
class Dispatched:
    kind: str
    user_id: UUID
    publication_id: UUID
    target_id: UUID
    delay: timedelta | None


class RecordingDispatch:
    def __init__(self) -> None:
        self.queue: list[Dispatched] = []
        self.history: list[Dispatched] = []

    def _add(  # noqa: PLR0913, PLR0917
        self,
        kind: str,
        session: AsyncSession,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        delay: timedelta | None,
    ) -> None:
        entry = Dispatched(kind, user_id, publication_id, target_id, delay)

        async def commit() -> None:
            self.queue.append(entry)
            self.history.append(entry)

        after_commit(session, commit)

    def run(
        self,
        session: AsyncSession,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        *,
        delay: timedelta | None = None,
    ) -> None:
        self._add("run", session, user_id, publication_id, target_id, delay)

    def reconcile(
        self,
        session: AsyncSession,
        user_id: UUID,
        publication_id: UUID,
        target_id: UUID,
        *,
        delay: timedelta | None = None,
    ) -> None:
        self._add("reconcile", session, user_id, publication_id, target_id, delay)


class RecordingFeed:
    def __init__(self) -> None:
        self.messages: list[PublicationMessage] = []

    def emit(self, session: AsyncSession, message: PublicationMessage) -> None:
        async def commit() -> None:
            self.messages.append(message)

        after_commit(session, commit)

    def types(self) -> list[str]:
        return [message.type for message in self.messages]


class StaticPublicationRuntime:
    def __init__(self) -> None:
        self.limits_value = LIMITS
        self.credits: dict[Platform, int] = dict(PLATFORM_CREDITS)

    async def limits(self, session: AsyncSession) -> PublishingLimits:
        del session
        return self.limits_value

    async def credits_for(self, session: AsyncSession, platforms: Any) -> dict[Platform, int]:
        del session
        return {platform: self.credits[platform] for platform in set(platforms)}


class StaticPricing:
    def __init__(self, extra: int = 5) -> None:
        self.extra = extra
        self.durations: list[int | None] = []

    async def extra_aspect_credits(self, session: AsyncSession, duration_ms: int | None) -> int:
        del session
        self.durations.append(duration_ms)
        return self.extra


@dataclass
class PublicationRig:
    world: PublicationsWorld
    harness: PublishingHarness
    clock: FrozenClock
    credit_store: FakeCreditsStore
    ledger: CreditsService
    media: FakeMedia
    jobs: FakeJobs
    shares: FakeShares
    notifier: FakeNotifier
    throttle: FakeThrottle
    dispatch: RecordingDispatch
    feed: RecordingFeed
    runtime: StaticPublicationRuntime
    pricing: StaticPricing
    deps: PublicationDeps
    service: PublicationsService
    flow: PublishFlow
    runner: TargetRunner
    reconciler: Reconciler
    dispatcher: Dispatcher
    settlement: PublicationSettlementHooks

    @property
    def script(self):
        return self.harness.script

    def set_spec(self, platform: Platform, **overrides: Any) -> None:
        self.world.specs[platform.value] = make_spec(platform, **overrides)

    def add_account(self, platform: Platform, *, user_id: UUID = USER, external_id: str | None = None) -> UUID:
        identifier = new_id()
        account = ConnectedAccount(
            id=identifier,
            user_id=user_id,
            platform=platform.value,
            external_account_id=external_id or f"{platform.value}-{identifier}",
            account_type=None,
            handle=f"@{platform.value}",
            display_name=platform.value.title(),
            avatar_url=None,
            scopes=[],
            status="active",
            token_expires_at=None,
            last_validated_at=None,
            last_error=None,
            refresh_failures=0,
            disconnected_at=None,
            metadata_={},
            created_at=EPOCH,
            updated_at=EPOCH,
        )
        self.world.accounts[identifier] = account
        sealed = self.harness.vault.seal(
            identifier, TokenSet(access_token=SecretStr(f"token-{identifier}"), refresh_token=None)
        )
        self.world.credentials[identifier] = AccountCredential(
            connected_account_id=identifier,
            ciphertext=sealed.ciphertext,
            nonce=sealed.nonce,
            key_version=sealed.key_version,
        )
        return identifier

    def add_job(
        self,
        user_id: UUID = USER,
        *,
        aspects: tuple[Aspect, ...] = (Aspect.LANDSCAPE,),
        duration_ms: int = JOB_DURATION_MS,
        title: str = "How TCP works",
    ) -> PublishableJob:
        render_id = self.media.add_render(user_id, aspects, duration_ms)
        job = PublishableJob(new_id(), render_id, title, duration_ms, aspects)
        self.jobs.add(user_id, job)
        return job

    async def grant(self, user_id: UUID, amount: int) -> None:
        await self.ledger.grant(AsyncSession(), GrantCommand(user_id, amount, "promo", f"grant:{new_id()}"))

    async def wallet(self, user_id: UUID = USER) -> tuple[int, int]:
        view = await self.ledger.wallet(AsyncSession(), user_id)
        return view.balance, view.reserved

    async def pump(self, *, advance: bool = False, limit: int = 60) -> int:
        executed = 0
        for _ in range(limit):
            ready = [item for item in self.dispatch.queue if advance or not item.delay]
            if not ready:
                break
            item = ready[0]
            self.dispatch.queue.remove(item)
            if item.delay:
                self.clock.advance(item.delay)
            runner = self.runner.run if item.kind == "run" else self.reconciler.run
            await runner(item.user_id, item.publication_id, item.target_id)
            executed += 1
        return executed

    async def run_next_delayed(self) -> Dispatched:
        delayed = sorted(
            (item for item in self.dispatch.queue if item.delay), key=lambda item: item.delay or timedelta(0)
        )
        item = delayed[0]
        self.dispatch.queue.remove(item)
        self.clock.advance(item.delay or timedelta(0))
        runner = self.runner.run if item.kind == "run" else self.reconciler.run
        await runner(item.user_id, item.publication_id, item.target_id)
        return item

    async def release_reservations(self) -> None:
        for reservation in list(self.credit_store.reservations.values()):
            if reservation.status == "active":
                await self.ledger.release(AsyncSession(), reservation.id, f"manual:{reservation.id}")

    def target(self, target_id: UUID) -> PublicationTarget:
        return self.world.targets[target_id]

    def publication(self, publication_id: UUID) -> Publication:
        return self.world.publications[publication_id]

    def stall(self) -> None:
        self.clock.advance(STALL_AFTER + timedelta(minutes=1))


def make_rig(platforms: tuple[Platform, ...] = (Platform.YOUTUBE, Platform.DEVTO)) -> PublicationRig:
    world = PublicationsWorld()
    harness = make_harness(world=world, platforms=platforms)
    clock = harness.clock
    world.clock = clock
    for platform in platforms:
        world.specs[platform.value] = make_spec(platform, aspects=["16:9", "9:16"], title_max_chars=100)
    credit_store = FakeCreditsStore(clock)
    ledger = CreditsService(clock, make_settings().billing, store_factory=credit_store, audit=FakeAudit())
    media = FakeMedia()
    jobs = FakeJobs()
    shares = FakeShares()
    notifier = FakeNotifier()
    throttle = FakeThrottle()
    dispatch = RecordingDispatch()
    feed = RecordingFeed()
    runtime = StaticPublicationRuntime()
    pricing = StaticPricing()
    settlement = PublicationSettlementHooks()
    deps = PublicationDeps(
        transaction=world.transaction,
        store_factory=world.publication_store,
        jobs=jobs,
        media=media,
        accounts=harness.service,
        credits=TargetCredits(ledger, clock, world.record_audit),
        runtime=runtime,
        gate=harness.gate,
        pricing=pricing,
        dispatch=dispatch,
        feed=feed,
        clock=clock,
        audit=world.record_audit,
        settlement=settlement,
    )
    runner_deps = RunnerDeps(base=deps, shares=shares, throttle=throttle, notifier=notifier)
    concluder = Concluder(world.publication_store, dispatch, feed, notifier, clock, settlement=settlement)
    service = PublicationsService(deps)
    flow = PublishFlow(deps, service)
    return PublicationRig(
        world=world,
        harness=harness,
        clock=clock,
        credit_store=credit_store,
        ledger=ledger,
        media=media,
        jobs=jobs,
        shares=shares,
        notifier=notifier,
        throttle=throttle,
        dispatch=dispatch,
        feed=feed,
        runtime=runtime,
        pricing=pricing,
        deps=deps,
        service=service,
        flow=flow,
        runner=TargetRunner(runner_deps, concluder),
        reconciler=Reconciler(runner_deps, concluder),
        dispatcher=Dispatcher(deps, flow),
        settlement=settlement,
    )
