import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.db import after_commit, after_rollback
from motionile.engine.ffmpeg import FfmpegError, MediaProbe
from motionile.engine.studio import referenced_assets
from motionile.engine.studio.media import SourceFacts, UploadRejectedError, source_facts
from motionile.modules.media import studio_asset_media_prefix, studio_asset_private_prefix, studio_original_key
from motionile.modules.studio.domain import AssetSource, AssetStatus, TranscriptStatus
from motionile.modules.studio.exceptions import (
    StudioAssetInUseError,
    StudioAssetLimitError,
    StudioAssetNotFoundError,
    StudioJobNotImportableError,
    StudioUploadRejectedError,
)
from motionile.modules.studio.models import StudioAsset
from motionile.modules.studio.schemas import AssetView, JobImportRequest
from motionile.modules.studio.service import StudioService
from motionile.modules.studio.views import asset_view, document_of

DEFAULT_LABEL: Final = "Upload"
MAX_LABEL_CHARS: Final = 120
LABEL_NOISE: Final = re.compile(r"[\x00-\x1f\x7f]+")
EXTENSIONS: Final = {"mov": "mov", "mp4": "mp4", "m4a": "m4a", "3gp": "mp4", "3g2": "mp4", "mj2": "mp4"}
CONTENT_TYPES: Final = {
    "mp4": "video/mp4",
    "mov": "video/quicktime",
    "m4a": "audio/mp4",
    "webm": "video/webm",
    "mkv": "video/x-matroska",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
}
JOB_EXTENSION: Final = "mp4"

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ImportableVideo:
    job_id: UUID
    label: str
    aspect: str
    ai_disclosure: str | None


class JobVideos(Protocol):
    async def importable(
        self, session: AsyncSession, user_id: UUID, job_id: UUID, aspect: str | None, fallback: str
    ) -> ImportableVideo: ...


class UploadScanner(Protocol):
    async def scan(self, user_id: UUID, data: bytes) -> None: ...


class MediaProber(Protocol):
    async def probe(self, data: bytes) -> MediaProbe: ...


class AssetQueue(Protocol):
    def defer(self, session: AsyncSession, asset_id: UUID) -> None: ...


def upload_label(filename: str | None) -> str:
    if not filename:
        return DEFAULT_LABEL
    stem = PurePosixPath(filename.replace("\\", "/")).name
    cleaned = LABEL_NOISE.sub(" ", stem).strip()[:MAX_LABEL_CHARS].strip()
    return cleaned or DEFAULT_LABEL


def original_extension(facts: SourceFacts) -> str:
    if facts.container == "matroska":
        return "mkv"
    if facts.container == "webm":
        return "webm"
    return EXTENSIONS.get(facts.container, facts.container)


async def single_chunk(data: bytes) -> AsyncIterator[bytes]:
    yield data


class StudioAssetService:
    def __init__(
        self,
        studio: StudioService,
        *,
        scanner: UploadScanner,
        prober: MediaProber,
        videos: JobVideos,
        queue: AssetQueue,
    ) -> None:
        self._studio = studio
        self._scanner = scanner
        self._prober = prober
        self._videos = videos
        self._queue = queue

    async def upload_limit(self) -> int:
        async with self._studio.deps.transaction() as session:
            return (await self._studio.deps.settings.limits(session)).upload_max_bytes

    async def list_assets(self, user_id: UUID, project_id: UUID) -> list[AssetView]:
        deps = self._studio.deps
        async with deps.transaction() as session:
            store = self._studio.store(session)
            await self._studio.owned_project(store, user_id, project_id)
            assets = await store.assets(user_id, project_id)
        return [await asset_view(asset, deps.urls, deps.url_ttl) for asset in assets]

    async def get_asset(self, user_id: UUID, project_id: UUID, asset_id: UUID) -> AssetView:
        deps = self._studio.deps
        async with deps.transaction() as session:
            asset = await self._owned_asset(session, user_id, project_id, asset_id)
        return await asset_view(asset, deps.urls, deps.url_ttl)

    async def import_job(self, user_id: UUID, project_id: UUID, request: JobImportRequest) -> AssetView:
        deps = self._studio.deps
        async with deps.transaction() as session:
            await self._studio.require_enabled(session)
            store = self._studio.store(session)
            project = await self._studio.owned_project(store, user_id, project_id, lock=True)
            await self._require_room(session, project_id)
            video = await self._videos.importable(session, user_id, request.job_id, request.aspect, project.aspect)
            asset = StudioAsset(
                project_id=project_id,
                user_id=user_id,
                source=AssetSource.MOTIONILE_JOB.value,
                kind="video",
                status=AssetStatus.PENDING.value,
                label=video.label[:MAX_LABEL_CHARS] or "Motionile video",
                source_job_id=video.job_id,
                source_aspect=video.aspect,
                original_extension=JOB_EXTENSION,
                original_size_bytes=0,
                has_audio=True,
                transcript_status=TranscriptStatus.PENDING.value,
                ai_disclosure=video.ai_disclosure,
                thumbnail_count=0,
            )
            await store.add(asset)
            self._queue.defer(session, asset.id)
            logger.info("studio.asset_imported", project_id=str(project_id), asset_id=str(asset.id))
            return await asset_view(asset, deps.urls, deps.url_ttl)

    async def upload(self, user_id: UUID, project_id: UUID, data: bytes, filename: str | None) -> AssetView:
        deps = self._studio.deps
        async with deps.transaction() as session:
            await self._studio.require_enabled(session)
            limits = await deps.settings.limits(session)
            await self._studio.owned_project(self._studio.store(session), user_id, project_id)
            await self._require_room(session, project_id)
        await self._scanner.scan(user_id, data)
        facts = await self._facts(data, limits.upload_max_seconds * 1000)
        asset_id = UUID(deps.new_id())
        extension = original_extension(facts)
        key = studio_original_key(user_id, project_id, asset_id, extension)
        await deps.storage.put(
            key, single_chunk(data), content_type=CONTENT_TYPES.get(extension, "application/octet-stream")
        )
        storage = deps.storage

        async def discard_original() -> None:
            await storage.delete(key)

        async with deps.transaction() as session:
            after_rollback(session, discard_original)
            store = self._studio.store(session)
            await self._studio.owned_project(store, user_id, project_id, lock=True)
            await self._require_room(session, project_id)
            asset = StudioAsset(
                id=asset_id,
                project_id=project_id,
                user_id=user_id,
                source=AssetSource.UPLOAD.value,
                kind=facts.kind,
                status=AssetStatus.PENDING.value,
                label=upload_label(filename),
                original_extension=extension,
                original_size_bytes=len(data),
                duration_ms=facts.duration_ms,
                width=facts.width,
                height=facts.height,
                has_audio=facts.has_audio,
                transcript_status=(TranscriptStatus.PENDING if facts.has_audio else TranscriptStatus.NONE).value,
                thumbnail_count=0,
            )
            await store.add(asset)
            self._queue.defer(session, asset.id)
            logger.info("studio.asset_uploaded", project_id=str(project_id), asset_id=str(asset.id), kind=facts.kind)
            return await asset_view(asset, deps.urls, deps.url_ttl)

    async def delete_asset(self, user_id: UUID, project_id: UUID, asset_id: UUID) -> None:
        deps = self._studio.deps
        async with deps.transaction() as session:
            store = self._studio.store(session)
            project = await self._studio.owned_project(store, user_id, project_id, lock=True)
            if str(asset_id) in referenced_assets(document_of(project)):
                raise StudioAssetInUseError
            if not await store.delete_asset(user_id, project_id, asset_id):
                raise StudioAssetNotFoundError
            storage = deps.storage

            async def remove_objects() -> None:
                await storage.delete_prefix(studio_asset_media_prefix(user_id, project_id, asset_id))
                await storage.delete_prefix(studio_asset_private_prefix(user_id, project_id, asset_id))

            after_commit(session, remove_objects)

    async def _facts(self, data: bytes, max_duration_ms: int) -> SourceFacts:
        try:
            probe = await self._prober.probe(data)
            return source_facts(probe, max_duration_ms=max_duration_ms)
        except UploadRejectedError as error:
            raise StudioUploadRejectedError(str(error), code=error.code) from None
        except FfmpegError:
            raise StudioUploadRejectedError("The file cannot be read.", code="studio_upload_unreadable") from None

    async def _owned_asset(self, session: AsyncSession, user_id: UUID, project_id: UUID, asset_id: UUID) -> StudioAsset:
        store = self._studio.store(session)
        await self._studio.owned_project(store, user_id, project_id)
        asset = await store.asset(user_id, project_id, asset_id)
        if asset is None:
            raise StudioAssetNotFoundError
        return asset

    async def _require_room(self, session: AsyncSession, project_id: UUID) -> None:
        limit = (await self._studio.deps.settings.limits(session)).max_assets_per_project
        if await self._studio.store(session).count_assets(project_id) >= limit:
            raise StudioAssetLimitError(extensions={"limit": limit})


def not_importable(message: str) -> StudioJobNotImportableError:
    return StudioJobNotImportableError(message)
