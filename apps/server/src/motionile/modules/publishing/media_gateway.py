from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Final
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from motionile.modules.media import (
    Aspect,
    MediaService,
    RenderNotFoundError,
    RenderStatus,
    RenditionFile,
)
from motionile.modules.publishing.ports import MediaBundle, RenderOutcome
from motionile.modules.publishing.providers import MediaSource

MAX_SUBTITLE_BYTES: Final = 2 * 1024 * 1024
FAILED_RENDER_STATUSES: Final = frozenset({RenderStatus.FAILED, RenderStatus.CANCELLED})


class StorageStream:
    def __init__(self, media: MediaService, user_id: UUID, key: str) -> None:
        self._media = media
        self._user_id = user_id
        self._key = key

    async def open(self, offset: int = 0) -> AsyncIterator[bytes]:
        skip = offset
        async for chunk in self._media.open_object(self._key, owner_user_id=self._user_id):
            if skip >= len(chunk):
                skip -= len(chunk)
                continue
            yield chunk[skip:]
            skip = 0


class MediaGateway:
    def __init__(self, media: MediaService) -> None:
        self._media = media

    async def renditions(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> list[RenditionFile]:
        return await self._media.rendition_files(session, user_id, render_id)

    async def start_aspect_render(self, session: AsyncSession, user_id: UUID, render_id: UUID, aspect: Aspect) -> UUID:
        view = await self._media.render_aspect_variant(session, user_id, render_id, aspect)
        return view.id

    async def render_outcome(self, session: AsyncSession, user_id: UUID, render_id: UUID) -> RenderOutcome:
        try:
            view = await self._media.get_render(session, user_id, render_id)
        except RenderNotFoundError:
            return RenderOutcome.FAILED
        if view.status is RenderStatus.COMPLETED:
            return RenderOutcome.READY
        if view.status in FAILED_RENDER_STATUSES:
            return RenderOutcome.FAILED
        return RenderOutcome.PENDING

    async def bundle(
        self, user_id: UUID, file: RenditionFile, *, pull_ttl: timedelta | None, with_video: bool
    ) -> MediaBundle:
        video = await self._video(user_id, file, pull_ttl) if with_video else None
        thumbnail = (
            MediaSource(
                content_type=file.poster_content_type or "image/jpeg",
                size_bytes=file.poster_size_bytes,
                stream=StorageStream(self._media, user_id, file.poster_key),
            )
            if file.poster_key is not None
            else None
        )
        subtitles = await self._subtitles(user_id, file) if with_video else None
        return MediaBundle(video=video, thumbnail=thumbnail, subtitles=subtitles)

    async def _video(self, user_id: UUID, file: RenditionFile, pull_ttl: timedelta | None) -> MediaSource:
        signed = (
            await self._media.signed_url(file.storage_key, pull_ttl, owner_user_id=user_id)
            if pull_ttl is not None
            else None
        )
        return MediaSource(
            content_type=file.content_type,
            size_bytes=file.size_bytes,
            stream=StorageStream(self._media, user_id, file.storage_key),
            signed_url=signed,
            duration_ms=file.duration_ms,
            width=file.width,
            height=file.height,
        )

    async def _subtitles(self, user_id: UUID, file: RenditionFile) -> bytes | None:
        if file.subtitles_srt_key is None:
            return None
        body = bytearray()
        async for chunk in self._media.open_object(file.subtitles_srt_key, owner_user_id=user_id):
            body.extend(chunk)
            if len(body) > MAX_SUBTITLE_BYTES:
                return None
        return bytes(body)
