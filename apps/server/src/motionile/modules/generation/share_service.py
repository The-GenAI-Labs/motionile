import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Final, Protocol
from uuid import UUID

import structlog
from pydantic import ValidationError
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.clock import Clock
from motionile.core.redis import RedisStore
from motionile.engine.ai.job_options import AspectName, JobOptions, JobStatus
from motionile.modules.generation.exceptions import (
    JobNotFoundError,
    JobNotShareableError,
    PreviewNotShareableError,
    ShareBlockedError,
    ShareNotFoundError,
    ShareRenditionNotFoundError,
)
from motionile.modules.generation.models import Job, ShareLink
from motionile.modules.generation.ports import MediaCreditSource
from motionile.modules.generation.share_repository import ShareStore, SqlShareRepository
from motionile.modules.generation.share_schemas import ShareCreateRequest, SharedVideoView, ShareLinkView
from motionile.modules.generation.slugs import lookup_slug, new_slug
from motionile.modules.generation.views import disclosure_of
from motionile.modules.media import RenditionStatus, RenditionView, SignedRendition

type ShareStoreFactory = Callable[[AsyncSession], ShareStore]

VIEW_NAMESPACE: Final = "share.view"
VIEW_WINDOW: Final = timedelta(hours=1)
SLUG_ATTEMPTS: Final = 5
VIEWER_DIGEST_CHARS: Final = 32
PREVIEW_OPTION: Final = "preview"
ASPECT_NAMES: Final[tuple[AspectName, ...]] = ("16:9", "9:16", "1:1")

logger = structlog.get_logger(__name__)


class ShareMedia(Protocol):
    async def renditions_for(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> list[RenditionView]: ...

    async def signed_rendition(
        self, session: AsyncSession, owner_user_id: UUID, render_id: UUID, rendition_id: UUID, ttl: timedelta
    ) -> SignedRendition | None: ...


class ViewCounter(Protocol):
    async def first_view(self, slug: str, viewer: str) -> bool: ...


class RedisViewCounter:
    def __init__(self, store: RedisStore) -> None:
        self._store = store

    async def first_view(self, slug: str, viewer: str) -> bool:
        digest = hashlib.sha256(viewer.encode("utf-8")).hexdigest()[:VIEWER_DIGEST_CHARS]
        key = self._store.keys.key(VIEW_NAMESPACE, slug, digest)
        try:
            return await self._store.set_if_absent(key, b"1", ttl=VIEW_WINDOW)
        except (RedisError, OSError):
            logger.warning("generation.share_view_count_failed")
            return False


def share_url(web_origin: str, slug: str) -> str:
    return f"{web_origin.rstrip('/')}/v/{slug}"


def pick_rendition(renditions: list[RenditionView], request: ShareCreateRequest) -> RenditionView:
    for rendition in renditions:
        if rendition.status is not RenditionStatus.READY:
            continue
        if request.rendition_id is not None and rendition.id == request.rendition_id:
            return rendition
        if request.aspect is not None and rendition.aspect.value == request.aspect:
            return rendition
    raise ShareRenditionNotFoundError


@dataclass(frozen=True, slots=True)
class ShareTarget:
    link_id: UUID
    job_id: UUID
    owner_id: UUID


@dataclass(frozen=True, slots=True)
class ShareSubject:
    link_id: UUID
    slug: str
    url: str
    job_id: UUID
    owner_id: UUID
    title: str
    voice_id: UUID | None
    voice_is_cloned: bool
    revoked_at: datetime | None
    blocked_at: datetime | None
    block_reason: str | None


def job_voice(job: Job) -> tuple[UUID | None, bool]:
    try:
        options = JobOptions.model_validate(job.options)
    except ValidationError:
        return None, False
    return options.voice_id, options.voice_is_cloned


def aspect_name(value: str) -> AspectName:
    return next(name for name in ASPECT_NAMES if name == value)


class ShareService:
    def __init__(  # noqa: PLR0913
        self,
        media: ShareMedia,
        clock: Clock,
        views: ViewCounter,
        *,
        media_credits: MediaCreditSource,
        web_origin: str,
        playback_ttl: timedelta,
        store_factory: ShareStoreFactory = SqlShareRepository,
        slug_factory: Callable[[], str] = new_slug,
    ) -> None:
        self._media = media
        self._clock = clock
        self._views = views
        self._credits = media_credits
        self._web_origin = web_origin
        self._playback_ttl = playback_ttl
        self._store_factory = store_factory
        self._slug_factory = slug_factory

    async def create(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, request: ShareCreateRequest
    ) -> ShareLinkView:
        store = self._store_factory(session)
        job = await store.owned_job(user_id, job_id)
        if job is None:
            raise JobNotFoundError
        if job.options.get(PREVIEW_OPTION) is True:
            raise PreviewNotShareableError
        if job.status != JobStatus.COMPLETED.value or job.render_id is None:
            raise JobNotShareableError
        if await store.job_blocked(job.id):
            raise ShareBlockedError
        renditions = await self._media.renditions_for(session, user_id, job.render_id)
        rendition = pick_rendition(renditions, request)
        await store.revoke(job.id, rendition.id, self._clock.now())
        link = await self._insert(store, job.id, rendition.id, request.allow_indexing)
        return ShareLinkView(
            slug=link.slug,
            url=share_url(self._web_origin, link.slug),
            rendition_id=rendition.id,
            aspect=aspect_name(rendition.aspect.value),
            allow_indexing=link.is_public,
            view_count=link.view_count,
            created_at=link.created_at,
        )

    async def ensure_link(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, *, allow_indexing: bool
    ) -> ShareLinkView:
        store = self._store_factory(session)
        job = await store.owned_job(user_id, job_id)
        if job is None:
            raise JobNotFoundError
        if job.options.get(PREVIEW_OPTION) is True:
            raise PreviewNotShareableError
        if job.status != JobStatus.COMPLETED.value or job.render_id is None:
            raise JobNotShareableError
        if await store.job_blocked(job.id):
            raise ShareBlockedError
        ready = [
            rendition
            for rendition in await self._media.renditions_for(session, user_id, job.render_id)
            if rendition.status is RenditionStatus.READY
        ]
        if not ready:
            raise ShareRenditionNotFoundError
        by_id = {rendition.id: rendition for rendition in ready}
        for link in await store.active_for_job(job.id, self._clock.now()):
            existing = by_id.get(link.rendition_id)
            if existing is not None:
                return ShareLinkView(
                    slug=link.slug,
                    url=share_url(self._web_origin, link.slug),
                    rendition_id=existing.id,
                    aspect=aspect_name(existing.aspect.value),
                    allow_indexing=link.is_public,
                    view_count=link.view_count,
                    created_at=link.created_at,
                )
        preferred = next((rendition for rendition in ready if rendition.aspect.value == "16:9"), ready[0])
        return await self.create(
            session, user_id, job_id, ShareCreateRequest(rendition_id=preferred.id, allow_indexing=allow_indexing)
        )

    async def current(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> ShareLinkView | None:
        store = self._store_factory(session)
        job = await store.owned_job(user_id, job_id)
        if job is None:
            raise JobNotFoundError
        if job.render_id is None:
            return None
        renditions = {item.id: item for item in await self._media.renditions_for(session, user_id, job.render_id)}
        for link in await store.active_for_job(job.id, self._clock.now()):
            rendition = renditions.get(link.rendition_id)
            if rendition is not None:
                return ShareLinkView(
                    slug=link.slug,
                    url=share_url(self._web_origin, link.slug),
                    rendition_id=rendition.id,
                    aspect=aspect_name(rendition.aspect.value),
                    allow_indexing=link.is_public,
                    view_count=link.view_count,
                    created_at=link.created_at,
                )
        return None

    async def revoke(self, session: AsyncSession, user_id: UUID, job_id: UUID) -> int:
        store = self._store_factory(session)
        job = await store.owned_job(user_id, job_id)
        if job is None:
            raise JobNotFoundError
        return await store.revoke(job.id, None, self._clock.now())

    async def view(self, session: AsyncSession, slug: str, viewer: str, *, count_view: bool = True) -> SharedVideoView:
        store = self._store_factory(session)
        link, job, render_id = await self._live_link(store, slug)
        signed = await self._media.signed_rendition(
            session, job.user_id, render_id, link.rendition_id, self._playback_ttl
        )
        if signed is None:
            raise ShareNotFoundError
        content = await store.approved_content(job.id) or {}
        if count_view:
            await self._count(store, link, viewer)
        return SharedVideoView(
            title=str(content.get("title") or job.query),
            summary=str(content["summary"]) if content.get("summary") else None,
            language=str(content["language"]) if content.get("language") else None,
            duration_ms=signed.duration_ms,
            aspect=aspect_name(signed.aspect.value),
            width=signed.width,
            height=signed.height,
            poster_url=signed.poster_url,
            playback_url=signed.url,
            playback_expires_in_seconds=int(signed.expires_in.total_seconds()),
            allow_indexing=link.is_public,
            uploaded_at=job.completed_at or link.created_at,
            music_attribution=await self._music_attribution(session, job.user_id, render_id, link.rendition_id),
            ai_disclosure=disclosure_of(job),
            media_credits=await self._credits.media_credits(session, job.user_id, job.id),
        )

    async def record_view(self, session: AsyncSession, slug: str, viewer: str) -> None:
        store = self._store_factory(session)
        link, _job, _render_id = await self._live_link(store, slug)
        await self._count(store, link, viewer)

    async def _live_link(self, store: ShareStore, slug: str) -> tuple[ShareLink, Job, UUID]:
        found = await store.find(lookup_slug(slug))
        if found is None or not self._available(found[0], found[1]):
            raise ShareNotFoundError
        link, job = found
        if job.render_id is None:
            raise ShareNotFoundError
        return link, job, job.render_id

    async def _count(self, store: ShareStore, link: ShareLink, viewer: str) -> None:
        if await self._views.first_view(link.slug, viewer):
            await store.record_view(link.id)

    async def _music_attribution(
        self, session: AsyncSession, owner_id: UUID, render_id: UUID, rendition_id: UUID
    ) -> str | None:
        views = await self._media.renditions_for(session, owner_id, render_id)
        attribution = next((view.attribution for view in views if view.id == rendition_id), None)
        if attribution is None:
            return None
        return attribution.attribution_text or f"{attribution.title} ({attribution.license_name})"

    def _available(self, link: ShareLink, job: Job) -> bool:
        expired = link.expires_at is not None and link.expires_at <= self._clock.now()
        live = link.revoked_at is None and link.blocked_at is None and not expired
        return live and job.status == JobStatus.COMPLETED.value

    async def report_target(self, session: AsyncSession, slug: str) -> ShareTarget | None:
        found = await self._store_factory(session).find(lookup_slug(slug))
        if found is None or not self._available(found[0], found[1]):
            return None
        link, job = found
        return ShareTarget(link_id=link.id, job_id=job.id, owner_id=job.user_id)

    async def subject(self, session: AsyncSession, link_id: UUID) -> ShareSubject | None:
        found = await self._store_factory(session).link_with_job(link_id)
        if found is None:
            return None
        link, job = found
        content = await self._store_factory(session).approved_content(job.id) or {}
        voice_id, cloned = job_voice(job)
        return ShareSubject(
            link_id=link.id,
            slug=link.slug,
            url=share_url(self._web_origin, link.slug),
            job_id=job.id,
            owner_id=job.user_id,
            title=str(content.get("title") or job.query),
            voice_id=voice_id,
            voice_is_cloned=cloned,
            revoked_at=link.revoked_at,
            blocked_at=link.blocked_at,
            block_reason=link.block_reason,
        )

    async def block(self, session: AsyncSession, link_id: UUID, moderator_id: UUID | None, reason: str) -> bool:
        return await self._store_factory(session).block(link_id, moderator_id, reason, self._clock.now())

    async def unblock(self, session: AsyncSession, link_id: UUID) -> bool:
        return await self._store_factory(session).unblock(link_id)

    async def _insert(self, store: ShareStore, job_id: UUID, rendition_id: UUID, allow_indexing: bool) -> ShareLink:
        for _ in range(SLUG_ATTEMPTS):
            link = await store.insert(job_id, rendition_id, self._slug_factory(), allow_indexing=allow_indexing)
            if link is not None:
                return link
        raise ShareSlugExhaustedError


class ShareSlugExhaustedError(RuntimeError):
    def __init__(self) -> None:
        super().__init__("could not allocate a share slug")
