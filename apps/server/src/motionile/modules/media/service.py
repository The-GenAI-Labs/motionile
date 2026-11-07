from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.brand.pronunciation import PronunciationPlan
from motionile.modules.audit import AuditContext
from motionile.modules.media.assets import AssetService
from motionile.modules.media.delivery import MediaDelivery, MediaSessionGrant
from motionile.modules.media.domain import Aspect, AssetStatus, RenderSource, RenderStatus, RenditionStatus, is_terminal
from motionile.modules.media.exceptions import (
    AssetNotFoundError,
    RenderNotFinishedError,
    RenderNotFoundError,
    RenderOptionsInvalidError,
)
from motionile.modules.media.keys import render_media_prefix, user_media_prefix
from motionile.modules.media.models import Asset, Render, Rendition
from motionile.modules.media.render_commands import RenderCommands
from motionile.modules.media.render_options import RenderOptions, ResolvedVoice, SceneScript, UploadNarration
from motionile.modules.media.render_view import music_track_id, render_view
from motionile.modules.media.repository import RenderStore, SqlRenderRepository
from motionile.modules.media.schemas import (
    MusicAttributionView,
    MusicTrackView,
    RenderView,
    RenditionView,
    content_credentials_view,
)

type RenderStoreFactory = Callable[[AsyncSession], RenderStore]

ASPECT_ORDER = {aspect: position for position, aspect in enumerate((Aspect.LANDSCAPE, Aspect.PORTRAIT, Aspect.SQUARE))}


@dataclass(frozen=True, slots=True)
class SignedRendition:
    rendition_id: UUID
    aspect: Aspect
    width: int
    height: int
    duration_ms: int | None
    url: str
    poster_url: str | None
    expires_in: timedelta


@dataclass(frozen=True, slots=True)
class RenditionFile:
    rendition_id: UUID
    render_id: UUID
    aspect: Aspect
    width: int
    height: int
    duration_ms: int | None
    storage_key: str
    size_bytes: int
    content_type: str
    burned_in_subtitles: bool
    poster_key: str | None
    poster_size_bytes: int
    poster_content_type: str | None
    subtitles_srt_key: str | None


class MediaService:
    def __init__(
        self,
        delivery: MediaDelivery,
        store_factory: RenderStoreFactory = SqlRenderRepository,
        *,
        commands: RenderCommands | None = None,
        assets: AssetService | None = None,
    ) -> None:
        self._delivery = delivery
        self._store_factory = store_factory
        self._commands = commands
        self._assets = assets

    @property
    def delivery(self) -> MediaDelivery:
        return self._delivery

    def media_session(self, user_id: UUID) -> MediaSessionGrant:
        return self._delivery.session(user_id)

    async def signed_url(self, key: str, ttl: timedelta, *, owner_user_id: UUID | None = None) -> str:
        return await self._delivery.signed_url(key, ttl, owner_user_id=owner_user_id)

    def _render_commands(self) -> RenderCommands:
        if self._commands is None:
            raise RuntimeError("this MediaService was built without render commands")
        return self._commands

    async def create_render(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_id: UUID,
        composition_html: str,
        options: RenderOptions,
        source: RenderSource,
        *,
        audio_uploads: Mapping[str, bytes] | None = None,
        context: AuditContext | None = None,
    ) -> RenderView:
        return await self._render_commands().create_render(
            session, user_id, composition_html, options, source, audio_uploads=audio_uploads, context=context
        )

    async def cancel_render(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> RenderView:
        return await self._render_commands().cancel_render(session, user_id, render_id)

    async def narrate(  # noqa: PLR0913
        self,
        session: AsyncSession,
        user_id: UUID,
        scenes: Sequence[SceneScript],
        voice: ResolvedVoice,
        *,
        padding_ms: int | None = None,
        job_id: UUID | None = None,
        pronunciation: PronunciationPlan | None = None,
    ) -> NarrationDocument:
        return await self._render_commands().narrate(
            session, user_id, scenes, voice, padding_ms=padding_ms, job_id=job_id, pronunciation=pronunciation
        )

    async def selectable_music(self, session: AsyncSession) -> list[MusicTrackView]:
        return await self._render_commands().selectable_music(session)

    async def get_render(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> RenderView:
        return render_view(await self._owned_render(session, user_id, render_id))

    async def renditions_for(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> list[RenditionView]:
        render = await self._owned_render(session, user_id, render_id)
        store = self._store_factory(session)
        renditions = sorted(
            await store.renditions(render.id), key=lambda item: ASPECT_ORDER.get(Aspect(item.aspect), len(ASPECT_ORDER))
        )
        asset_ids = {
            asset_id
            for asset_id in (
                render.subtitles_vtt_asset_id,
                render.subtitles_srt_asset_id,
                *(item.asset_id for item in renditions),
                *(item.poster_webp_asset_id for item in renditions),
                *(item.poster_jpeg_asset_id for item in renditions),
            )
            if asset_id is not None
        }
        assets = await store.assets_by_ids(user_id, asset_ids)
        attribution = await self._attribution(store, render)
        subtitles_url = await self._url(user_id, assets, render.subtitles_vtt_asset_id)
        subtitles_srt_url = await self._url(user_id, assets, render.subtitles_srt_asset_id)
        return [
            await self._rendition_view(
                user_id,
                item,
                assets,
                attribution=attribution,
                subtitles_url=subtitles_url,
                subtitles_srt_url=subtitles_srt_url,
            )
            for item in renditions
        ]

    async def signed_rendition(
        self, session: AsyncSession, owner_user_id: UUID, render_id: UUID, rendition_id: UUID, ttl: timedelta
    ) -> SignedRendition | None:
        store = self._store_factory(session)
        render = await store.get_render(owner_user_id, render_id)
        if render is None:
            return None
        rendition = next((item for item in await store.renditions(render.id) if item.id == rendition_id), None)
        if rendition is None or rendition.status != RenditionStatus.READY.value or rendition.asset_id is None:
            return None
        assets = await store.assets_by_ids(
            owner_user_id, {item for item in (rendition.asset_id, rendition.poster_webp_asset_id) if item is not None}
        )
        video = assets.get(rendition.asset_id)
        if video is None or video.status != AssetStatus.READY.value:
            return None
        poster = assets.get(rendition.poster_webp_asset_id) if rendition.poster_webp_asset_id is not None else None
        poster_ready = poster is not None and poster.status == AssetStatus.READY.value
        return SignedRendition(
            rendition_id=rendition.id,
            aspect=Aspect(rendition.aspect),
            width=rendition.width,
            height=rendition.height,
            duration_ms=rendition.duration_ms,
            url=await self._delivery.signed_url(video.storage_key, ttl, owner_user_id=owner_user_id),
            poster_url=(
                await self._delivery.signed_url(poster.storage_key, ttl, owner_user_id=owner_user_id)
                if poster is not None and poster_ready
                else None
            ),
            expires_in=ttl,
        )

    async def rendition_files(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> list[RenditionFile]:
        render = await self._owned_render(session, user_id, render_id)
        store = self._store_factory(session)
        ready = [item for item in await store.renditions(render.id) if item.status == RenditionStatus.READY.value]
        asset_ids = {
            asset_id
            for asset_id in (
                render.subtitles_srt_asset_id,
                *(item.asset_id for item in ready),
                *(item.poster_jpeg_asset_id for item in ready),
            )
            if asset_id is not None
        }
        assets = await store.assets_by_ids(user_id, asset_ids)
        subtitles = assets.get(render.subtitles_srt_asset_id) if render.subtitles_srt_asset_id is not None else None
        files: list[RenditionFile] = []
        for item in sorted(ready, key=lambda entry: ASPECT_ORDER.get(Aspect(entry.aspect), len(ASPECT_ORDER))):
            video = assets.get(item.asset_id) if item.asset_id is not None else None
            if video is None or video.status != AssetStatus.READY.value:
                continue
            poster = assets.get(item.poster_jpeg_asset_id) if item.poster_jpeg_asset_id is not None else None
            poster_ready = poster is not None and poster.status == AssetStatus.READY.value
            files.append(
                RenditionFile(
                    rendition_id=item.id,
                    render_id=render.id,
                    aspect=Aspect(item.aspect),
                    width=item.width,
                    height=item.height,
                    duration_ms=item.duration_ms,
                    storage_key=video.storage_key,
                    size_bytes=video.size_bytes,
                    content_type=video.content_type,
                    burned_in_subtitles=item.burned_in_subtitles,
                    poster_key=poster.storage_key if poster is not None and poster_ready else None,
                    poster_size_bytes=poster.size_bytes if poster is not None and poster_ready else 0,
                    poster_content_type=poster.content_type if poster is not None and poster_ready else None,
                    subtitles_srt_key=subtitles.storage_key
                    if subtitles is not None and subtitles.status == AssetStatus.READY.value
                    else None,
                )
            )
        return files

    async def render_aspect_variant(
        self, session: AsyncSession, user_id: UUID, render_id: UUID, aspect: Aspect
    ) -> RenderView:
        if self._assets is None:
            raise RuntimeError("this MediaService was built without an asset service")
        source = await self._owned_render(session, user_id, render_id)
        options = RenderOptions.model_validate(source.options)
        if isinstance(options.narration, UploadNarration):
            raise RenderOptionsInvalidError(
                "A render with uploaded narration cannot be rendered again.", code="render_not_repeatable"
            )
        composition = await self._assets.get(session, user_id, source.composition_asset_id)
        html = (await self._assets.read_bytes(composition)).decode("utf-8")
        variant = options.model_copy(update={"aspects": [aspect]})
        return await self.create_render(session, user_id, html, variant, RenderSource.JOB)

    def open_object(self, key: str, *, owner_user_id: UUID) -> AsyncIterator[bytes]:
        if self._assets is None:
            raise RuntimeError("this MediaService was built without an asset service")
        if not key.startswith(user_media_prefix(owner_user_id)):
            raise AssetNotFoundError
        return self._assets.read_key(key)

    async def delete_render(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> None:
        if self._assets is None:
            raise RuntimeError("this MediaService was built without an asset service")
        render = await self._owned_render(session, user_id, render_id)
        if not is_terminal(RenderStatus(render.status)):
            raise RenderNotFinishedError
        await self._store_factory(session).delete_render(user_id, render.id)
        await self._assets.delete_by_prefix(session, user_id, render_media_prefix(user_id, render.id))

    async def _owned_render(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> Render:
        render = await self._store_factory(session).get_render(user_id, render_id)
        if render is None:
            raise RenderNotFoundError
        return render

    async def _attribution(self, store: RenderStore, render: Render) -> MusicAttributionView | None:
        track_id = music_track_id(render)
        if track_id is None:
            return None
        track = await store.music_track(track_id)
        if track is None:
            return None
        return MusicAttributionView(
            track_id=track.id,
            title=track.title,
            license_name=track.license_name,
            license_url=track.license_url,
            attribution_text=track.attribution_text,
        )

    async def _url(self, owner_user_id: UUID, assets: dict[UUID, Asset], asset_id: UUID | None) -> str | None:
        asset = assets.get(asset_id) if asset_id is not None else None
        if asset is None or asset.status != AssetStatus.READY.value:
            return None
        return await self._delivery.url_for(asset.storage_key, owner_user_id=owner_user_id)

    async def _rendition_view(  # noqa: PLR0913
        self,
        owner_user_id: UUID,
        rendition: Rendition,
        assets: dict[UUID, Asset],
        *,
        attribution: MusicAttributionView | None,
        subtitles_url: str | None,
        subtitles_srt_url: str | None,
    ) -> RenditionView:
        ready = rendition.status == RenditionStatus.READY.value
        return RenditionView(
            id=rendition.id,
            aspect=Aspect(rendition.aspect),
            width=rendition.width,
            height=rendition.height,
            duration_ms=rendition.duration_ms,
            status=RenditionStatus(rendition.status),
            burned_in_subtitles=rendition.burned_in_subtitles,
            url=await self._url(owner_user_id, assets, rendition.asset_id) if ready else None,
            poster_url=await self._url(owner_user_id, assets, rendition.poster_webp_asset_id),
            poster_jpeg_url=await self._url(owner_user_id, assets, rendition.poster_jpeg_asset_id),
            subtitles_url=subtitles_url,
            subtitles_srt_url=subtitles_srt_url,
            attribution=attribution,
            content_credentials=content_credentials_view(rendition.c2pa_status, rendition.c2pa_trust),
        )
