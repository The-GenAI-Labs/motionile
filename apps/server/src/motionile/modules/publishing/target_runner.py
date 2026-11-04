import re
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.errors import AppError
from motionile.modules.media import Aspect, RenditionFile
from motionile.modules.publishing.article_embed import place_video
from motionile.modules.publishing.checkpoints import (
    STARTED_KEY,
    UPLOAD_KEY,
    WARNINGS_KEY,
    Embed,
    embed_of,
    render_id_of,
    render_started,
    started_at_of,
    upload_handle_of,
    warning_codes,
)
from motionile.modules.publishing.conclusion import Concluder, dependency_closed
from motionile.modules.publishing.domain import (
    PULL_URL_PLATFORMS,
    ContentKind,
    Platform,
    PublicationStatus,
    TargetStatus,
)
from motionile.modules.publishing.exceptions import (
    AccountNeedsReconnectError,
    AccountNotConnectedError,
    AccountNotFoundError,
    AccountRefreshUnavailableError,
    CredentialsUnreadableError,
)
from motionile.modules.publishing.graph import wants_embedded_video
from motionile.modules.publishing.models import PlatformSpec, Publication, PublicationTarget
from motionile.modules.publishing.ports import (
    PublicationNotifier,
    RenderOutcome,
    ShareLinks,
    Throttle,
    ThrottleLimits,
)
from motionile.modules.publishing.providers import (
    AccountContext,
    ClassifiedError,
    ErrorClass,
    PostState,
    PublisherProvider,
    PublishRequest,
    PublishResult,
    Stage,
    StatusQuery,
    UploadHandle,
)
from motionile.modules.publishing.publication_repository import PublicationStore
from motionile.modules.publishing.publication_support import PublicationDeps, announce
from motionile.modules.publishing.runtime import PublishingLimits
from motionile.modules.publishing.target_credits import RELEASED_VALUES
from motionile.modules.publishing.transitions import move_target, patch_target

logger = structlog.get_logger(__name__)

MAX_BACKOFF: Final = timedelta(hours=1)
RENDER_POLL: Final = timedelta(seconds=10)
MAX_DEFERS: Final = 48
MAX_DEFER_WAIT: Final = timedelta(days=1)
MAX_ERROR_CHARS: Final = 2_000
FALLBACK_WAIT: Final = timedelta(minutes=15)
CODE_PATTERN: Final = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
UNEXPECTED_CODE: Final = "publishing_failed"
SESSION_EXPIRED_CODE: Final = "upload_session_expired"
USER_DELETED_CODE: Final = "user_deleted"
INTERRUPTED: Final = ClassifiedError(
    ErrorClass.TRANSIENT,
    "worker_interrupted",
    "The worker stopped while the post was being created.",
    ambiguous=True,
)
STATUS_WINDOW: Final = timedelta(minutes=10)
WORKING_STATUSES: Final = frozenset({TargetStatus.UPLOADING, TargetStatus.PUBLISHING})


@dataclass(frozen=True)
class RunnerDeps:
    base: PublicationDeps
    shares: ShareLinks
    throttle: Throttle
    notifier: PublicationNotifier


@dataclass(frozen=True, slots=True)
class Waiting:
    render_id: UUID
    started: bool = False


@dataclass(frozen=True, slots=True)
class Rejected:
    code: str
    message: str


NOT_ENABLED: Final = Rejected("platform_not_enabled", "Publishing to this platform is not available.")


@dataclass
class Plan:
    user_id: UUID
    publication_id: UUID
    target_id: UUID
    target: PublicationTarget
    spec: PlatformSpec
    file: RenditionFile
    embed: Embed
    limits: PublishingLimits
    state: dict[str, Any] = field(default_factory=dict[str, Any])


class TargetLostError(Exception):
    pass


class CheckpointWriter:
    def __init__(self, runner: "TargetRunner", plan: Plan) -> None:
        self._runner = runner
        self._plan = plan

    async def save(self, handle: UploadHandle) -> None:
        await self._runner.checkpoint(self._plan, handle)


def safe_code(code: str) -> str:
    return code if CODE_PATTERN.fullmatch(code) else UNEXPECTED_CODE


def backoff(limits: PublishingLimits, attempts: int) -> timedelta:
    return min(limits.retry_backoff * (2 ** max(attempts - 1, 0)), MAX_BACKOFF)


class TargetRunner:
    def __init__(self, deps: RunnerDeps, concluder: Concluder) -> None:
        self._deps = deps
        self._concluder = concluder

    async def run(self, user_id: UUID, publication_id: UUID, target_id: UUID) -> None:
        plan = await self._begin(user_id, publication_id, target_id)
        if plan is None:
            return
        try:
            await self._execute(plan)
        except TargetLostError:
            logger.info("publishing.target_lost", target_id=str(target_id))

    async def checkpoint(self, plan: Plan, handle: UploadHandle) -> None:
        base = self._deps.base
        async with base.transaction() as session:
            store = base.store_factory(session)
            state = {
                **plan.state,
                "upload": handle.to_state(),
                "stage": "uploaded" if handle.completed else "uploading",
            }
            updated = await patch_target(
                store,
                plan.user_id,
                plan.target,
                {TargetStatus.UPLOADING},
                state=state,
                last_attempt_at=base.clock.now(),
            )
            if updated is None:
                raise TargetLostError
            plan.state = state

    async def _begin(self, user_id: UUID, publication_id: UUID, target_id: UUID) -> Plan | None:
        base = self._deps.base
        async with base.transaction() as session:
            store = base.store_factory(session)
            loaded = await self._load_running(store, user_id, publication_id, target_id)
            if loaded is None:
                return None
            publication, target = loaded
            if not await self._admit(session, store, user_id, publication, target):
                return None
            spec = await store.get_spec(target.platform)
            if spec is None:
                await self._reject(session, store, user_id, publication, target, NOT_ENABLED)
                return None
            dependencies = await self._settled_dependencies(session, store, user_id, publication, target)
            if dependencies is None:
                return None
            return await self._plan(session, store, user_id, publication, target, spec, dependencies)

    async def _admit(
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
    ) -> bool:
        status = TargetStatus(target.status)
        if status is TargetStatus.PUBLISHING:
            await self._mark_unknown(session, store, user_id, publication, target, INTERRUPTED)
            return False
        if status not in {TargetStatus.PENDING, TargetStatus.UPLOADING}:
            return False
        if await store.user_is_active(user_id):
            return True
        await self._deps.base.credits.release(session, user_id, target)
        stopped = await move_target(
            store,
            user_id,
            target,
            TargetStatus.CANCELLED if status is TargetStatus.PENDING else TargetStatus.FAILED,
            last_error_code=USER_DELETED_CODE,
            error_class=ErrorClass.REJECTED.value,
            **RELEASED_VALUES,
        )
        if stopped is not None:
            await self._concluder.conclude(session, user_id, publication, stopped)
        return False

    @staticmethod
    async def _load_running(
        store: PublicationStore, user_id: UUID, publication_id: UUID, target_id: UUID
    ) -> tuple[Publication, PublicationTarget] | None:
        publication = await store.get_publication(user_id, publication_id, lock=True)
        if publication is None or publication.status != PublicationStatus.PUBLISHING.value:
            return None
        target = await store.get_target(user_id, target_id, lock=True)
        if target is None or target.publication_id != publication.id:
            return None
        return publication, target

    async def _settled_dependencies(
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
    ) -> list[PublicationTarget] | None:
        if target.status != TargetStatus.PENDING.value:
            return []
        base = self._deps.base
        now = base.clock.now()
        if target.next_attempt_at is not None and target.next_attempt_at > now:
            base.dispatch.run(session, user_id, publication.id, target.id, delay=target.next_attempt_at - now)
            return None
        siblings = await store.targets_of(user_id, publication.id)
        dependencies = [item for item in siblings if item.id in target.depends_on]
        if any(not dependency_closed(item) for item in dependencies):
            await patch_target(store, user_id, target, {TargetStatus.PENDING}, next_attempt_at=None)
            return None
        return dependencies

    async def _plan(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        spec: PlatformSpec,
        dependencies: list[PublicationTarget],
    ) -> Plan | None:
        base = self._deps.base
        job = await base.jobs.publishable(session, user_id, publication.job_id)
        located = await self._locate(session, store, user_id, target, job.id, job.render_id)
        if isinstance(located, Rejected):
            await self._reject(session, store, user_id, publication, target, located)
            return None
        if isinstance(located, Waiting):
            await self._wait_for_render(session, store, user_id, publication, target, located)
            return None
        limits = await base.runtime.limits(session)
        if target.status == TargetStatus.UPLOADING.value:
            plan = Plan(user_id, publication.id, target.id, target, spec, located, embed_of(target.state), limits)
            plan.state = dict(target.state)
            return plan
        embed = await self._embed(session, user_id, publication, target, dependencies)
        state = {
            **target.state,
            "stage": "claimed",
            STARTED_KEY: base.clock.now().isoformat(),
            "embed": {"url": embed.url, "canonicalUrl": embed.canonical_url, "source": embed.source},
        }
        claimed = await move_target(
            store,
            user_id,
            target,
            TargetStatus.UPLOADING,
            attempts=target.attempts + 1,
            last_attempt_at=base.clock.now(),
            next_attempt_at=None,
            last_error=None,
            last_error_code=None,
            error_class=None,
            rendition_id=located.rendition_id,
            state=state,
        )
        if claimed is None:
            return None
        announce(base, session, publication, "target.uploading", claimed)
        plan = Plan(user_id, publication.id, target.id, claimed, spec, located, embed, limits)
        plan.state = dict(state)
        return plan

    async def _locate(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        target: PublicationTarget,
        job_id: UUID,
        job_render_id: UUID,
    ) -> RenditionFile | Waiting | Rejected:
        media = self._deps.base.media
        files = await media.renditions(session, user_id, job_render_id)
        match = next((item for item in files if item.aspect.value == target.aspect), None)
        if match is not None:
            return match
        own = render_id_of(target.state)
        reusable = await store.reusable_renders(user_id, job_id, target.aspect)
        candidates: list[UUID] = [own] if own is not None else []
        candidates.extend(render_id for render_id in reusable if render_id not in candidates)
        for render_id in candidates:
            outcome = await media.render_outcome(session, user_id, render_id)
            if outcome is RenderOutcome.READY:
                ready = next(
                    (
                        item
                        for item in await media.renditions(session, user_id, render_id)
                        if item.aspect.value == target.aspect
                    ),
                    None,
                )
                if ready is not None:
                    return ready
            elif outcome is RenderOutcome.PENDING:
                return Waiting(render_id)
            elif render_id == own:
                return Rejected("rendition_failed", "The extra video format could not be rendered.")
        try:
            started = await media.start_aspect_render(session, user_id, job_render_id, Aspect(target.aspect))
        except AppError as error:
            return Rejected(safe_code(error.code), str(error.detail or error.title))
        return Waiting(started, started=True)

    async def _wait_for_render(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        waiting: Waiting,
    ) -> None:
        base = self._deps.base
        now = base.clock.now()
        state = {
            **target.state,
            "stage": "rendering",
            "render": {
                "renderId": str(waiting.render_id),
                "aspect": target.aspect,
                "started": waiting.started or render_started(target.state),
            },
        }
        updated = await patch_target(
            store,
            user_id,
            target,
            {TargetStatus.PENDING, TargetStatus.UPLOADING},
            state=state,
            next_attempt_at=now + RENDER_POLL,
        )
        base.dispatch.run(session, user_id, publication.id, target.id, delay=RENDER_POLL)
        announce(base, session, publication, "target.rendering", updated or target)

    async def _embed(
        self,
        session: AsyncSession,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        dependencies: list[PublicationTarget],
    ) -> Embed:
        settings = target.settings
        embeds = wants_embedded_video(Platform(target.platform), settings)
        explicit = settings.get("canonicalUrl")
        canonical_to_share = settings.get("canonicalToShare") is True
        url: str | None = None
        source: str | None = None
        if embeds:
            live = next(
                (item for item in dependencies if item.status == TargetStatus.PUBLISHED.value and item.external_url),
                None,
            )
            if live is not None:
                url, source = live.external_url, "video"
        share_url: str | None = None
        if (embeds and url is None) or canonical_to_share:
            try:
                share_url = await self._deps.shares.ensure(
                    session, user_id, publication.job_id, allow_indexing=settings.get("shareAllowIndexing") is True
                )
            except AppError:
                logger.warning("publishing.share_link_unavailable", target_id=str(target.id))
        if embeds and url is None and share_url is not None:
            url, source = share_url, "share"
        canonical = explicit if isinstance(explicit, str) else (share_url if canonical_to_share else None)
        return Embed(url, canonical, source)

    async def _execute(self, plan: Plan) -> None:
        base = self._deps.base
        target = plan.target
        try:
            loaded = await base.accounts.runtime_context(plan.user_id, target.connected_account_id)
        except (
            AccountNeedsReconnectError,
            AccountNotConnectedError,
            AccountNotFoundError,
            CredentialsUnreadableError,
        ) as error:
            await self._fail(plan, ClassifiedError(ErrorClass.AUTH, safe_code(error.code), error.title))
            return
        except AccountRefreshUnavailableError as error:
            await self._after_error(
                plan, ClassifiedError(ErrorClass.TRANSIENT, safe_code(error.code), error.title), Stage.REFRESH
            )
            return
        provider = base.accounts.provider_of(loaded)
        spec = plan.spec
        admission = await self._deps.throttle.admit(
            Platform(target.platform),
            target.connected_account_id,
            ThrottleLimits(spec.rate_limit_per_hour, spec.rate_limit_per_day, spec.account_limit_per_day),
        )
        if not admission.allowed:
            await self._defer(
                plan,
                admission.wait,
                ClassifiedError(
                    ErrorClass.RATE_LIMITED,
                    "platform_rate_limited",
                    "Waiting for the platform publishing limit to reset.",
                    retry_after=admission.wait,
                ),
            )
            return
        request = await self._request(plan, provider)
        sink = CheckpointWriter(self, plan)
        handle = upload_handle_of(plan.state)
        stage = Stage.PREPARE
        try:
            if handle is None:
                handle = await provider.prepare(loaded.context, request)
                await self.checkpoint(plan, handle)
            if not handle.completed:
                stage = Stage.UPLOAD
                handle = await provider.upload(loaded.context, handle, request, sink)
                await self.checkpoint(plan, handle)
        except TargetLostError:
            raise
        except Exception as error:
            classified = provider.classify_error(error, stage)
            if stage is Stage.UPLOAD and classified.code == SESSION_EXPIRED_CODE:
                await self._recover_session(plan, provider, loaded.context, handle, classified)
            else:
                await self._after_error(plan, classified, stage)
            return
        if not await self._begin_publish(plan):
            return
        try:
            result = await provider.publish(loaded.context, handle, request)
        except Exception as error:
            await self._after_error(plan, provider.classify_error(error, Stage.PUBLISH), Stage.PUBLISH)
            return
        url = result.external_url
        if url is None:
            url = await self._resolve_url(plan, provider, loaded.context, result)
        await self._succeed(plan, result, url)

    async def _recover_session(
        self,
        plan: Plan,
        provider: PublisherProvider,
        context: AccountContext,
        handle: UploadHandle | None,
        lost: ClassifiedError,
    ) -> None:
        now = self._deps.base.clock.now()
        started = started_at_of(plan.state) or now - timedelta(hours=1)
        query = StatusQuery(
            window_start=started - STATUS_WINDOW,
            window_end=now,
            title=plan.target.title,
            caption=plan.target.caption,
            handle=handle,
        )
        try:
            found = await provider.fetch_status(context, query)
        except Exception as error:
            await self._after_error(plan, provider.classify_error(error, Stage.FETCH_STATUS), Stage.FETCH_STATUS)
            return
        if found.state is PostState.FAILED:
            await self._fail(
                plan,
                ClassifiedError(ErrorClass.REJECTED, "platform_reported_failed", found.detail or lost.message),
            )
        elif found.state is PostState.NOT_FOUND:
            await self._restart_upload(plan, lost)
        elif await self._begin_publish(plan):
            if found.state is PostState.PUBLISHED and found.external_post_id is not None:
                await self._succeed(plan, PublishResult(found.external_post_id, found.external_url), found.external_url)
            else:
                await self._unknown(plan, lost)

    async def _restart_upload(self, plan: Plan, lost: ClassifiedError) -> None:
        if plan.target.attempts < plan.limits.max_attempts:
            await self._defer(
                plan,
                backoff(plan.limits, plan.target.attempts),
                lost,
                consume_attempt=True,
                drop=frozenset({UPLOAD_KEY}),
            )
        else:
            await self._fail(plan, lost)

    async def _request(self, plan: Plan, provider: PublisherProvider) -> PublishRequest:
        target = plan.target
        platform = Platform(target.platform)
        is_video = platform.content_kind is ContentKind.VIDEO
        bundle = await self._deps.base.media.bundle(
            plan.user_id,
            plan.file,
            pull_ttl=provider.config.pull_url_ttl if platform in PULL_URL_PLATFORMS else None,
            with_video=is_video,
        )
        article = dict(target.article) if target.article is not None else None
        embed_url = plan.embed.url
        if article is not None:
            article, placed = place_video(article, platform, embed_url, target.settings)
            embed_url = None if placed else embed_url
        return PublishRequest(
            target_id=target.id,
            title=target.title,
            caption=target.caption,
            hashtags=tuple(target.hashtags),
            video=bundle.video if is_video else None,
            thumbnail=bundle.thumbnail,
            subtitles=bundle.subtitles,
            settings=dict(target.settings),
            article=article,
            embed_url=embed_url,
            canonical_url=plan.embed.canonical_url,
        )

    async def _begin_publish(self, plan: Plan) -> bool:
        base = self._deps.base
        async with base.transaction() as session:
            store = base.store_factory(session)
            state = {**plan.state, "stage": "publishing"}
            moved = await move_target(
                store,
                plan.user_id,
                plan.target,
                TargetStatus.PUBLISHING,
                state=state,
                last_attempt_at=base.clock.now(),
            )
            if moved is None:
                return False
            plan.state = state
            publication = await store.get_publication(plan.user_id, plan.publication_id)
            if publication is not None:
                announce(base, session, publication, "target.publishing", moved)
            return True

    async def _resolve_url(
        self, plan: Plan, provider: PublisherProvider, context: AccountContext, result: PublishResult
    ) -> str | None:
        now = self._deps.base.clock.now()
        try:
            found = await provider.fetch_status(
                context,
                StatusQuery(
                    window_start=now - STATUS_WINDOW,
                    window_end=now,
                    external_post_id=result.external_post_id,
                    title=plan.target.title,
                    caption=plan.target.caption,
                ),
            )
        except Exception:
            logger.warning("publishing.url_lookup_failed", target_id=str(plan.target_id))
            return None
        return found.external_url

    async def _succeed(self, plan: Plan, result: PublishResult, url: str | None) -> None:
        base = self._deps.base
        async with base.transaction() as session:
            opened = await self._open(session, plan, {TargetStatus.PUBLISHING})
            if opened is None:
                return
            store, publication, target = opened
            now = base.clock.now()
            state = {
                **plan.state,
                "stage": "published",
                "post": {"externalPostId": result.external_post_id},
                WARNINGS_KEY: warning_codes(result.state),
            }
            published = await move_target(
                store,
                plan.user_id,
                target,
                TargetStatus.PUBLISHED,
                external_post_id=result.external_post_id,
                external_url=url,
                published_at=now,
                last_error=None,
                last_error_code=None,
                error_class=None,
                next_attempt_at=None,
                state=state,
            )
            if published is None:
                return
            settlement = await base.credits.settle(session, plan.user_id, published)
            settled = (
                await patch_target(
                    store, plan.user_id, published, {TargetStatus.PUBLISHED}, **settlement.values(published)
                )
                or published
            )
            await self._concluder.conclude(session, plan.user_id, publication, settled)

    async def _after_error(self, plan: Plan, classified: ClassifiedError, stage: Stage) -> None:
        error_class = classified.error_class
        if error_class is ErrorClass.AUTH:
            await self._fail(plan, classified)
            await self._deps.base.accounts.flag_failure(
                plan.user_id, plan.target.connected_account_id, safe_code(classified.code)
            )
            return
        if error_class is ErrorClass.RATE_LIMITED:
            await self._defer(plan, classified.retry_after or FALLBACK_WAIT, classified)
            return
        if error_class is ErrorClass.TRANSIENT:
            if stage is Stage.PUBLISH and classified.ambiguous:
                await self._unknown(plan, classified)
            elif plan.target.attempts < plan.limits.max_attempts:
                await self._defer(plan, backoff(plan.limits, plan.target.attempts), classified, consume_attempt=True)
            else:
                await self._fail(plan, classified)
            return
        await self._fail(plan, classified)

    async def _fail(self, plan: Plan, classified: ClassifiedError) -> None:
        base = self._deps.base
        async with base.transaction() as session:
            opened = await self._open(session, plan, WORKING_STATUSES | {TargetStatus.PENDING})
            if opened is None:
                return
            store, publication, target = opened
            await base.credits.release(session, plan.user_id, target)
            failed = await move_target(
                store,
                plan.user_id,
                target,
                TargetStatus.FAILED,
                last_error=classified.message[:MAX_ERROR_CHARS],
                last_error_code=safe_code(classified.code),
                error_class=classified.error_class.value,
                next_attempt_at=None,
                **RELEASED_VALUES,
            )
            if failed is None:
                return
            await self._concluder.conclude(session, plan.user_id, publication, failed)

    async def _defer(
        self,
        plan: Plan,
        wait: timedelta,
        classified: ClassifiedError,
        *,
        consume_attempt: bool = False,
        drop: frozenset[str] = frozenset(),
    ) -> None:
        base = self._deps.base
        async with base.transaction() as session:
            opened = await self._open(session, plan, WORKING_STATUSES)
            if opened is None:
                return
            store, publication, target = opened
            defers = int(target.state.get("defers", 0)) + (0 if consume_attempt else 1)
            if defers > MAX_DEFERS:
                await base.credits.release(session, plan.user_id, target)
                failed = await move_target(
                    store,
                    plan.user_id,
                    target,
                    TargetStatus.FAILED,
                    last_error=classified.message[:MAX_ERROR_CHARS],
                    last_error_code=safe_code(classified.code),
                    error_class=classified.error_class.value,
                    **RELEASED_VALUES,
                )
                if failed is not None:
                    await self._concluder.conclude(session, plan.user_id, publication, failed)
                return
            now = base.clock.now()
            wait = min(wait, MAX_DEFER_WAIT)
            retry_at = now + wait
            extension = await base.credits.extend(session, plan.user_id, target, wait)
            kept = extension.state if extension is not None else target.state
            moved = await move_target(
                store,
                plan.user_id,
                target,
                TargetStatus.PENDING,
                attempts=target.attempts if consume_attempt else max(target.attempts - 1, 0),
                next_attempt_at=retry_at,
                last_error=classified.message[:MAX_ERROR_CHARS],
                last_error_code=safe_code(classified.code),
                error_class=classified.error_class.value,
                state={
                    **{key: value for key, value in kept.items() if key not in drop},
                    "defers": defers,
                    "stage": "waiting",
                },
                **({"reservation_id": extension.reservation_id} if extension is not None else {}),
            )
            if moved is None:
                return
            base.dispatch.run(session, plan.user_id, publication.id, target.id, delay=wait)
            announce(base, session, publication, "target.retry_scheduled", moved, {"retryAt": retry_at.isoformat()})

    async def _unknown(self, plan: Plan, classified: ClassifiedError) -> None:
        base = self._deps.base
        async with base.transaction() as session:
            opened = await self._open(session, plan, {TargetStatus.PUBLISHING})
            if opened is None:
                return
            store, publication, target = opened
            await self._mark_unknown(session, store, plan.user_id, publication, target, classified)

    async def _mark_unknown(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        classified: ClassifiedError,
    ) -> None:
        base = self._deps.base
        now = base.clock.now()
        unknown = await move_target(
            store,
            user_id,
            target,
            TargetStatus.UNKNOWN,
            unknown_since=now,
            reconcile_attempts=0,
            last_error=classified.message[:MAX_ERROR_CHARS],
            last_error_code=safe_code(classified.code),
            error_class=classified.error_class.value,
            next_attempt_at=None,
            state={**target.state, "stage": "unknown"},
        )
        if unknown is None:
            return
        base.dispatch.reconcile(session, user_id, publication.id, unknown.id)
        await self._concluder.conclude(session, user_id, publication, unknown)

    async def _reject(  # noqa: PLR0913, PLR0917
        self,
        session: AsyncSession,
        store: PublicationStore,
        user_id: UUID,
        publication: Publication,
        target: PublicationTarget,
        rejected: Rejected,
    ) -> None:
        await self._deps.base.credits.release(session, user_id, target)
        kept = {key: value for key, value in target.state.items() if key not in {"render"}}
        failed = await move_target(
            store,
            user_id,
            target,
            TargetStatus.FAILED,
            last_error=rejected.message[:MAX_ERROR_CHARS],
            last_error_code=safe_code(rejected.code),
            error_class=ErrorClass.TRANSIENT.value
            if rejected.code == "rendition_failed"
            else ErrorClass.REJECTED.value,
            next_attempt_at=None,
            state=kept,
            **RELEASED_VALUES,
        )
        if failed is not None:
            await self._concluder.conclude(session, user_id, publication, failed)

    async def _open(
        self, session: AsyncSession, plan: Plan, expected: set[TargetStatus] | frozenset[TargetStatus]
    ) -> tuple[PublicationStore, Publication, PublicationTarget] | None:
        store = self._deps.base.store_factory(session)
        publication = await store.get_publication(plan.user_id, plan.publication_id, lock=True)
        if publication is None:
            return None
        target = await store.get_target(plan.user_id, plan.target_id, lock=True)
        if target is None or TargetStatus(target.status) not in expected:
            return None
        return store, publication, target
