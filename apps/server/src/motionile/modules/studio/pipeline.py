import asyncio
import hashlib
import shutil
import tempfile
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Protocol
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.alerts import raise_alert
from motionile.core.errors import AppError
from motionile.core.storage.base import ObjectNotFoundError, Storage
from motionile.engine.audio.providers.base import Transcriber
from motionile.engine.ffmpeg import FfmpegError, FfmpegTools, probe_file
from motionile.engine.provenance import AiDisclosure
from motionile.engine.studio import TimelineDocument, referenced_assets
from motionile.engine.studio.compile import ExportCanvas, ExportCompileError, compile_export, run_export
from motionile.engine.studio.media import (
    SOURCE_FORMATS,
    SourceFacts,
    UploadRejectedError,
    extract_poster,
    extract_speech,
    extract_thumbnails,
    sample_frames,
    source_facts,
    transcode_proxy,
    waveform_peaks,
)
from motionile.modules.credits import UsageEntry
from motionile.modules.media import (
    studio_asset_media_prefix,
    studio_asset_private_prefix,
    studio_export_key,
    studio_export_poster_key,
    studio_export_work_key,
    studio_export_work_prefix,
    studio_poster_key,
    studio_proxy_key,
    studio_thumbnails_key,
    studio_transcript_key,
    studio_waveform_key,
)
from motionile.modules.studio.domain import (
    ACTIVE_EXPORT_STATUSES,
    EXPORT_PROGRESS,
    TRANSCRIPT_USAGE_STAGE,
    AssetSource,
    AssetStatus,
    ExportCheckpoint,
    ExportStatus,
    TranscriptStatus,
    can_move,
    require_move,
    utc_day_start,
)
from motionile.modules.studio.events import StudioEvents
from motionile.modules.studio.export_service import finish_export
from motionile.modules.studio.models import StudioAsset, StudioExport
from motionile.modules.studio.ports import AssetQueue, UsageRecorder
from motionile.modules.studio.service import StudioService
from motionile.modules.studio.settings import ceil_div
from motionile.modules.studio.views import catalog_of, source_key, transcript_bytes

SAMPLED_FRAMES: Final = 3
MAX_IMPORT_SECONDS: Final = 1800
EXPORT_TITLE: Final = "Motionile Studio export"
POSTER_TITLE: Final = "Motionile Studio export poster"
VIDEO_TYPE: Final = "video/mp4"
JSON_TYPE: Final = "application/json"
JPEG_TYPE: Final = "image/jpeg"
AUDIO_PROXY: Final = "m4a"
VIDEO_PROXY: Final = "mp4"
ENCODED_NAME: Final = "encoded.mp4"
SIGNED_NAME: Final = "signed.mp4"
POSTER_NAME: Final = "poster.jpg"
CHUNK_BYTES: Final = 1024 * 1024
MS_PER_MINUTE: Final = 60_000
DEFAULT_MAX_ATTEMPTS: Final = 3
UNEXPECTED_ASSET_CODE: Final = "studio_asset_failed"
UNEXPECTED_EXPORT_CODE: Final = "studio_export_failed"
UNEXPECTED_EXPORT_MESSAGE: Final = "The export stopped because of an unexpected error."
UNDELIVERABLE_ALERT: Final = "studio.export_undeliverable"
CANCELLED_MESSAGE: Final = "The export was cancelled."

logger = structlog.get_logger(__name__)


class FrameScreen(Protocol):
    async def screen(self, user_id: UUID, asset_id: UUID, frame: bytes) -> None: ...


class RenditionKeys(Protocol):
    async def rendition_key(self, session: AsyncSession, user_id: UUID, job_id: UUID, aspect: str) -> str | None: ...


class VideoSigner(Protocol):
    async def sign(self, source: Path, target: Path, disclosure: AiDisclosure) -> "SignedVideo": ...

    async def sign_poster(self, source: Path, target: Path, disclosure: AiDisclosure) -> None: ...


@dataclass(frozen=True, slots=True)
class SignedVideo:
    manifest_sha256: bytes
    trust: str


type FontsWriter = Callable[[Path], Awaitable[Path]]


@dataclass(frozen=True, slots=True)
class WorkerConfig:
    tools: FfmpegTools
    work_root: Path
    stage_timeout_seconds: float
    export_timeout_seconds: float
    max_attempts: int = DEFAULT_MAX_ATTEMPTS


class AssetFailedError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


async def file_chunks(path: Path) -> AsyncIterator[bytes]:
    handle = await asyncio.to_thread(path.open, "rb")
    try:
        while True:
            chunk = await asyncio.to_thread(handle.read, CHUNK_BYTES)
            if not chunk:
                return
            yield chunk
    finally:
        await asyncio.to_thread(handle.close)


async def download_to(storage: Storage, key: str, target: Path) -> None:
    handle = await asyncio.to_thread(target.open, "wb")
    try:
        async for chunk in storage.get(key):
            await asyncio.to_thread(handle.write, chunk)
    except ObjectNotFoundError:
        raise AssetFailedError("studio_asset_missing") from None
    finally:
        await asyncio.to_thread(handle.close)


def file_digest(path: Path) -> tuple[int, bytes]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK_BYTES):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.digest()


async def work_directory(root: Path, prefix: str) -> Path:
    return Path(await asyncio.to_thread(tempfile.mkdtemp, prefix=prefix, dir=root))


async def remove_directory(directory: Path) -> None:
    await asyncio.to_thread(shutil.rmtree, directory, True)


async def single(data: bytes) -> AsyncIterator[bytes]:
    yield data


async def remove_asset_objects(storage: Storage, asset: StudioAsset) -> None:
    await storage.delete_prefix(studio_asset_media_prefix(asset.user_id, asset.project_id, asset.id))
    await storage.delete_prefix(studio_asset_private_prefix(asset.user_id, asset.project_id, asset.id))


async def fail_asset(studio: StudioService, events: StudioEvents, asset: StudioAsset, code: str) -> None:
    async with studio.deps.transaction() as session:
        moved = await studio.store(session).move_asset(
            asset.id,
            [AssetStatus.PENDING, AssetStatus.PROCESSING],
            AssetStatus.FAILED,
            {"error_code": code, "transcript_status": TranscriptStatus.NONE.value},
        )
    await remove_asset_objects(studio.deps.storage, asset)
    logger.warning("studio.asset_failed", asset_id=str(asset.id), code=code)
    if moved is not None:
        await events.asset_changed(moved.project_id, moved.id, moved.status)


async def claim_asset(studio: StudioService, asset_id: UUID, status: AssetStatus) -> StudioAsset | None:
    async with studio.deps.transaction() as session:
        store = studio.store(session)
        asset = await store.asset_for_task(asset_id)
        if asset is None or asset.status != status.value:
            return None
        if status is AssetStatus.PROCESSING and asset.screened_at is None:
            logger.warning("studio.unscreened_asset_refused", asset_id=str(asset_id))
            return None
        return await store.move_asset(asset_id, [status], status, {"dispatch_attempts": asset.dispatch_attempts + 1})


async def probed_facts(tools: FfmpegTools, source: Path) -> SourceFacts:
    probe = await probe_file(tools, source, formats=SOURCE_FORMATS)
    return source_facts(probe, max_duration_ms=MAX_IMPORT_SECONDS * 1000)


class AssetScreener:
    def __init__(  # noqa: PLR0913
        self,
        studio: StudioService,
        events: StudioEvents,
        config: WorkerConfig,
        *,
        transcriber: Transcriber,
        frames: FrameScreen,
        renditions: RenditionKeys,
        usage: UsageRecorder,
        processing: AssetQueue,
    ) -> None:
        self._studio = studio
        self._events = events
        self._config = config
        self._transcriber = transcriber
        self._frames = frames
        self._renditions = renditions
        self._usage = usage
        self._processing = processing

    async def screen(self, asset_id: UUID) -> None:
        asset = await claim_asset(self._studio, asset_id, AssetStatus.PENDING)
        if asset is None:
            return
        directory = await work_directory(self._config.work_root, "studio-screen-")
        try:
            values = await self._inspect(asset, directory)
        except AssetFailedError as error:
            await fail_asset(self._studio, self._events, asset, error.code)
            return
        except (FfmpegError, UploadRejectedError):
            await fail_asset(self._studio, self._events, asset, "studio_asset_unreadable")
            return
        except Exception:
            if asset.dispatch_attempts < self._config.max_attempts:
                raise
            logger.exception("studio.asset_screening_crashed", asset_id=str(asset.id))
            await fail_asset(self._studio, self._events, asset, UNEXPECTED_ASSET_CODE)
            return
        finally:
            await remove_directory(directory)
        deps = self._studio.deps
        async with deps.transaction() as session:
            moved = await self._studio.store(session).move_asset(
                asset.id,
                [AssetStatus.PENDING],
                AssetStatus.PROCESSING,
                {**values, "screened_at": deps.clock.now(), "dispatch_attempts": 0},
            )
            if moved is not None:
                self._processing.defer(session, moved.id)
        if moved is None:
            await remove_asset_objects(deps.storage, asset)
            return
        logger.info("studio.asset_screened", asset_id=str(asset.id), kind=moved.kind)
        await self._events.asset_changed(moved.project_id, moved.id, moved.status)

    async def _inspect(self, asset: StudioAsset, directory: Path) -> dict[str, object]:
        key = source_key(asset)
        if asset.source == AssetSource.MOTIONILE_JOB.value:
            await self._copy_rendition(asset, key)
        source = directory / f"original.{asset.original_extension}"
        await download_to(self._studio.deps.storage, key, source)
        facts = await probed_facts(self._config.tools, source)
        if asset.source == AssetSource.UPLOAD.value and facts.kind == "video":
            await self._screen_frames(asset, source, directory, facts)
        transcript = await self._transcribe(asset, source, directory, facts)
        return {
            "kind": facts.kind,
            "duration_ms": facts.duration_ms,
            "width": facts.width,
            "height": facts.height,
            "has_audio": facts.has_audio,
            "transcript_status": transcript.value,
        }

    async def _copy_rendition(self, asset: StudioAsset, key: str) -> None:
        storage = self._studio.deps.storage
        if await storage.exists(key):
            return
        if asset.source_job_id is None or asset.source_aspect is None:
            raise AssetFailedError("studio_job_not_importable")
        async with self._studio.deps.transaction() as session:
            rendition = await self._renditions.rendition_key(
                session, asset.user_id, asset.source_job_id, asset.source_aspect
            )
        if rendition is None:
            raise AssetFailedError("studio_job_not_importable")
        try:
            await storage.put(key, storage.get(rendition), content_type=VIDEO_TYPE)
        except ObjectNotFoundError:
            raise AssetFailedError("studio_asset_missing") from None

    async def _screen_frames(self, asset: StudioAsset, source: Path, directory: Path, facts: SourceFacts) -> None:
        frames = await sample_frames(
            self._config.tools,
            source,
            directory,
            facts.duration_ms,
            SAMPLED_FRAMES,
            timeout_seconds=self._config.stage_timeout_seconds,
        )
        for frame in frames:
            try:
                await self._frames.screen(asset.user_id, asset.id, await asyncio.to_thread(frame.read_bytes))
            except AppError as error:
                raise AssetFailedError(error.code) from None

    async def _transcribe(
        self, asset: StudioAsset, source: Path, directory: Path, facts: SourceFacts
    ) -> TranscriptStatus:
        if not facts.has_audio:
            return TranscriptStatus.NONE
        deps = self._studio.deps
        async with deps.transaction() as session:
            limits = await deps.settings.limits(session)
            used = await self._studio.store(session).transcribed_ms_since(
                asset.user_id, utc_day_start(deps.clock.now())
            )
        if limits.transcript_max_seconds <= 0 or facts.duration_ms > limits.transcript_max_seconds * 1000:
            return TranscriptStatus.UNAVAILABLE
        if used + facts.duration_ms > limits.transcript_daily_seconds_per_user * 1000:
            logger.info("studio.transcript_allowance_reached", asset_id=str(asset.id))
            return TranscriptStatus.LIMIT_REACHED
        speech = directory / "speech.wav"
        try:
            await extract_speech(self._config.tools, source, speech, timeout_seconds=self._config.stage_timeout_seconds)
            result = await self._transcriber.transcribe(await asyncio.to_thread(speech.read_bytes), "speech.wav", None)
        except Exception:
            logger.warning("studio.transcription_failed", asset_id=str(asset.id))
            return TranscriptStatus.UNAVAILABLE
        cost = ceil_div(facts.duration_ms * limits.transcript_cost_micros_per_minute, MS_PER_MINUTE)
        async with deps.transaction() as session:
            await self._usage.record(
                session,
                UsageEntry(
                    user_id=asset.user_id,
                    stage=TRANSCRIPT_USAGE_STAGE,
                    provider=self._transcriber.name,
                    key=f"studio:transcript:{asset.id}",
                    audio_ms=facts.duration_ms,
                    cost_micros_usd=cost,
                ),
            )
        if not result.words:
            return TranscriptStatus.UNAVAILABLE
        await deps.storage.put(
            studio_transcript_key(asset.user_id, asset.project_id, asset.id),
            single(transcript_bytes(result.words)),
            content_type=JSON_TYPE,
        )
        return TranscriptStatus.READY


class AssetProcessor:
    def __init__(self, studio: StudioService, events: StudioEvents, config: WorkerConfig) -> None:
        self._studio = studio
        self._events = events
        self._config = config

    async def process(self, asset_id: UUID) -> None:
        asset = await claim_asset(self._studio, asset_id, AssetStatus.PROCESSING)
        if asset is None:
            return
        directory = await work_directory(self._config.work_root, "studio-asset-")
        try:
            values = await self._derive(asset, directory)
        except AssetFailedError as error:
            await fail_asset(self._studio, self._events, asset, error.code)
            return
        except (FfmpegError, UploadRejectedError):
            await fail_asset(self._studio, self._events, asset, "studio_asset_unreadable")
            return
        except Exception:
            if asset.dispatch_attempts < self._config.max_attempts:
                raise
            logger.exception("studio.asset_processing_crashed", asset_id=str(asset.id))
            await fail_asset(self._studio, self._events, asset, UNEXPECTED_ASSET_CODE)
            return
        finally:
            await remove_directory(directory)
        async with self._studio.deps.transaction() as session:
            moved = await self._studio.store(session).move_asset(
                asset.id, [AssetStatus.PROCESSING], AssetStatus.READY, values
            )
        if moved is None:
            await remove_asset_objects(self._studio.deps.storage, asset)
            return
        logger.info("studio.asset_ready", asset_id=str(asset.id), kind=moved.kind)
        await self._events.asset_changed(moved.project_id, moved.id, moved.status)

    async def _derive(self, asset: StudioAsset, directory: Path) -> dict[str, object]:
        storage = self._studio.deps.storage
        source = directory / f"original.{asset.original_extension}"
        await download_to(storage, source_key(asset), source)
        tools = self._config.tools
        timeout = self._config.stage_timeout_seconds
        facts = await probed_facts(tools, source)
        proxy_extension = AUDIO_PROXY if facts.kind == "audio" else VIDEO_PROXY
        proxy = directory / f"proxy.{proxy_extension}"
        await transcode_proxy(tools, source, proxy, facts, timeout_seconds=timeout)
        owner, project = asset.user_id, asset.project_id
        thumbnails = 0
        if facts.kind == "video":
            poster = directory / "poster.jpg"
            await extract_poster(tools, proxy, poster, facts.duration_ms, timeout_seconds=timeout)
            strip = directory / "thumbnails.jpg"
            thumbnails = await extract_thumbnails(tools, proxy, strip, facts.duration_ms, timeout_seconds=timeout)
            await storage.put(studio_poster_key(owner, project, asset.id), file_chunks(poster), content_type=JPEG_TYPE)
            await storage.put(
                studio_thumbnails_key(owner, project, asset.id), file_chunks(strip), content_type=JPEG_TYPE
            )
        content_type = "audio/mp4" if facts.kind == "audio" else VIDEO_TYPE
        await storage.put(
            studio_proxy_key(owner, project, asset.id, proxy_extension), file_chunks(proxy), content_type=content_type
        )
        if facts.has_audio:
            peaks = await waveform_peaks(tools, source, facts.duration_ms, timeout_seconds=timeout)
            await storage.put(
                studio_waveform_key(owner, project, asset.id), single(peaks.to_json()), content_type=JSON_TYPE
            )
        return {
            "proxy_extension": proxy_extension,
            "thumbnail_count": thumbnails,
            "processed_at": self._studio.deps.clock.now(),
        }


def disclosure_of(assets: list[StudioAsset], document: TimelineDocument) -> AiDisclosure:
    used = referenced_assets(document)
    synthetic = any(
        asset.ai_disclosure == AiDisclosure.REALISTIC_SYNTHETIC.value for asset in assets if str(asset.id) in used
    )
    return AiDisclosure.REALISTIC_SYNTHETIC if synthetic else AiDisclosure.AI_ASSISTED


async def deliver_export(studio: StudioService, events: StudioEvents, export: StudioExport) -> bool:
    deps = studio.deps
    storage = deps.storage
    try:
        await storage.put(
            studio_export_key(export.user_id, export.project_id, export.id),
            storage.get(studio_export_work_key(export.id, SIGNED_NAME)),
            content_type=VIDEO_TYPE,
        )
        await storage.put(
            studio_export_poster_key(export.user_id, export.project_id, export.id),
            storage.get(studio_export_work_key(export.id, POSTER_NAME)),
            content_type=JPEG_TYPE,
        )
    except ObjectNotFoundError:
        raise_alert(UNDELIVERABLE_ALERT, export_id=str(export.id))
        return False
    async with deps.transaction() as session:
        delivered = await studio.store(session).mark_delivered(export.id, deps.clock.now())
    await storage.delete_prefix(studio_export_work_prefix(export.id))
    if delivered is None:
        return False
    logger.info("studio.export_delivered", export_id=str(export.id))
    await events.export_changed(delivered.id, delivered.status, delivered.progress, None)
    return True


class ExportCancelledError(Exception):
    pass


class ExportRunner:
    def __init__(
        self,
        studio: StudioService,
        events: StudioEvents,
        config: WorkerConfig,
        *,
        signer: VideoSigner | None,
        fonts: FontsWriter,
    ) -> None:
        self._studio = studio
        self._events = events
        self._config = config
        self._signer = signer
        self._fonts = fonts

    async def run(self, export_id: UUID) -> None:
        export = await self._load(export_id)
        if export is None:
            return
        if export.status == ExportStatus.COMPLETED.value:
            await deliver_export(self._studio, self._events, export)
            return
        directory = await work_directory(self._config.work_root, "studio-export-")
        try:
            await self._produce(export, directory)
        except ExportCancelledError:
            await self._finish(export, ExportStatus.CANCELLED, None, CANCELLED_MESSAGE)
        except (ExportCompileError, FfmpegError) as error:
            logger.warning("studio.export_encode_failed", export_id=str(export.id), error=type(error).__name__)
            await self._finish(
                export, ExportStatus.FAILED, "studio_export_encode_failed", "The video could not be encoded."
            )
        except AssetFailedError as error:
            await self._finish(export, ExportStatus.FAILED, error.code, "A media item of the export is missing.")
        except ProvenanceError:
            await self._finish(
                export, ExportStatus.FAILED, "provenance_failed", "The content credentials could not be verified."
            )
        except Exception:
            if export.dispatch_attempts < self._config.max_attempts:
                raise
            logger.exception("studio.export_crashed", export_id=str(export.id))
            await self._finish(export, ExportStatus.FAILED, UNEXPECTED_EXPORT_CODE, UNEXPECTED_EXPORT_MESSAGE)
        finally:
            await remove_directory(directory)

    async def _produce(self, export: StudioExport, directory: Path) -> None:
        if export.checkpoint is None:
            export = await self._encode(export, directory)
        if export.checkpoint == ExportCheckpoint.ENCODED.value:
            export = await self._sign(export, directory)
        if export.checkpoint == ExportCheckpoint.SIGNED.value:
            export = await self._store(export, directory)
        await self._complete(export)

    async def _load(self, export_id: UUID) -> StudioExport | None:
        async with self._studio.deps.transaction() as session:
            store = self._studio.store(session)
            export = await store.export_for_task(export_id, lock=True)
            if export is None:
                return None
            status = ExportStatus(export.status)
            if status is ExportStatus.COMPLETED:
                return export if export.delivered_at is None else None
            if status not in ACTIVE_EXPORT_STATUSES:
                return None
            if export.cancel_requested_at is not None and can_move(status, ExportStatus.CANCELLED):
                await finish_export(
                    self._studio, session, export, ExportStatus.CANCELLED, error_code=None, message=CANCELLED_MESSAGE
                )
                return None
            attempts = export.dispatch_attempts + 1
            if status is not ExportStatus.QUEUED:
                return await store.save_export(export.id, {"dispatch_attempts": attempts})
            moved = await store.move_export(
                export.id,
                [ExportStatus.QUEUED],
                ExportStatus.PREPARING,
                {
                    "progress": EXPORT_PROGRESS[ExportStatus.PREPARING],
                    "started_at": self._studio.deps.clock.now(),
                    "dispatch_attempts": attempts,
                },
            )
        if moved is not None:
            await self._events.export_changed(moved.id, moved.status, moved.progress, None)
        return moved

    async def _advance(self, export: StudioExport, target: ExportStatus, values: dict[str, object]) -> StudioExport:
        async with self._studio.deps.transaction() as session:
            store = self._studio.store(session)
            current = await store.export_for_task(export.id, lock=True)
            if current is None:
                raise ExportCancelledError
            status = ExportStatus(current.status)
            if current.cancel_requested_at is not None and can_move(status, ExportStatus.CANCELLED):
                raise ExportCancelledError
            if status is not target:
                require_move(status, target)
            moved = await store.move_export(
                export.id, [status], target, {"progress": EXPORT_PROGRESS[target], **values}
            )
        if moved is None:
            raise ExportCancelledError
        await self._events.export_changed(moved.id, moved.status, moved.progress, None)
        return moved

    async def _checkpoint(
        self, export: StudioExport, checkpoint: ExportCheckpoint, values: dict[str, object]
    ) -> StudioExport:
        async with self._studio.deps.transaction() as session:
            saved = await self._studio.store(session).save_export(export.id, {"checkpoint": checkpoint.value, **values})
        if saved is None:
            raise ExportCancelledError
        return saved

    async def _encode(self, export: StudioExport, directory: Path) -> StudioExport:
        export = await self._advance(export, ExportStatus.ENCODING, {})
        document = TimelineDocument.model_validate(export.document)
        async with self._studio.deps.transaction() as session:
            assets = await self._studio.store(session).assets(export.user_id, export.project_id)
        catalog = catalog_of(assets)
        used = referenced_assets(document)
        if not used <= set(catalog):
            raise AssetFailedError("studio_asset_missing")
        sources: dict[str, Path] = {}
        for asset in assets:
            if str(asset.id) in used:
                target = directory / "inputs" / f"{asset.id}.{asset.original_extension}"
                await asyncio.to_thread(target.parent.mkdir, parents=True, exist_ok=True)
                await download_to(self._studio.deps.storage, source_key(asset), target)
                sources[str(asset.id)] = target
        fonts = await self._fonts(directory / "fonts")
        canvas = ExportCanvas(export.width, export.height, document.fps)
        output = directory / ENCODED_NAME
        compiled = compile_export(
            document, catalog, sources, canvas, output, work_directory=directory / "plan", fonts_directory=fonts
        )
        await run_export(
            self._config.tools, compiled, directory / "plan", timeout_seconds=self._config.export_timeout_seconds
        )
        await self._studio.deps.storage.put(
            studio_export_work_key(export.id, ENCODED_NAME), file_chunks(output), content_type=VIDEO_TYPE
        )
        disclosure = disclosure_of(assets, document)
        return await self._checkpoint(export, ExportCheckpoint.ENCODED, {"ai_disclosure": disclosure.value})

    async def _sign(self, export: StudioExport, directory: Path) -> StudioExport:
        export = await self._advance(export, ExportStatus.SIGNING, {})
        encoded = directory / ENCODED_NAME
        if not encoded.exists():
            await download_to(self._studio.deps.storage, studio_export_work_key(export.id, ENCODED_NAME), encoded)
        signed = directory / SIGNED_NAME
        values: dict[str, object] = {}
        if self._signer is None:
            await asyncio.to_thread(shutil.copyfile, encoded, signed)
        else:
            disclosure = AiDisclosure(export.ai_disclosure or AiDisclosure.AI_ASSISTED.value)
            try:
                result = await self._signer.sign(encoded, signed, disclosure)
            except Exception as error:
                raise ProvenanceError from error
            values = {
                "c2pa_status": "verified",
                "c2pa_trust": result.trust,
                "c2pa_manifest_sha256": result.manifest_sha256,
                "c2pa_signed_at": self._studio.deps.clock.now(),
            }
        await self._studio.deps.storage.put(
            studio_export_work_key(export.id, SIGNED_NAME), file_chunks(signed), content_type=VIDEO_TYPE
        )
        return await self._checkpoint(export, ExportCheckpoint.SIGNED, values)

    async def _store(self, export: StudioExport, directory: Path) -> StudioExport:
        export = await self._advance(export, ExportStatus.STORING, {})
        signed = directory / SIGNED_NAME
        if not signed.exists():
            await download_to(self._studio.deps.storage, studio_export_work_key(export.id, SIGNED_NAME), signed)
        frame = directory / "export-frame.jpg"
        await extract_poster(
            self._config.tools, signed, frame, export.duration_ms, timeout_seconds=self._config.stage_timeout_seconds
        )
        poster = await self._signed_poster(export, frame, directory / "export-poster.jpg")
        await self._studio.deps.storage.put(
            studio_export_work_key(export.id, POSTER_NAME), file_chunks(poster), content_type=JPEG_TYPE
        )
        size, digest = await asyncio.to_thread(file_digest, signed)
        return await self._checkpoint(export, ExportCheckpoint.STORED, {"size_bytes": size, "sha256": digest})

    async def _signed_poster(self, export: StudioExport, frame: Path, poster: Path) -> Path:
        if self._signer is None:
            return frame
        disclosure = AiDisclosure(export.ai_disclosure or AiDisclosure.AI_ASSISTED.value)
        try:
            await self._signer.sign_poster(frame, poster, disclosure)
        except Exception as error:
            raise ProvenanceError from error
        return poster

    async def _complete(self, export: StudioExport) -> None:
        async with self._studio.deps.transaction() as session:
            current = await self._studio.store(session).export_for_task(export.id, lock=True)
            if current is None:
                raise ExportCancelledError
            finished = await finish_export(
                self._studio, session, current, ExportStatus.COMPLETED, error_code=None, message=None
            )
        if finished is not None:
            await deliver_export(self._studio, self._events, finished)

    async def _finish(self, export: StudioExport, target: ExportStatus, code: str | None, message: str) -> None:
        async with self._studio.deps.transaction() as session:
            current = await self._studio.store(session).export_for_task(export.id, lock=True)
            finished = (
                await finish_export(self._studio, session, current, target, error_code=code, message=message)
                if current is not None
                else None
            )
        await self._studio.deps.storage.delete_prefix(studio_export_work_prefix(export.id))
        if finished is not None:
            await self._events.export_changed(finished.id, finished.status, finished.progress, finished.error_code)


class ProvenanceError(Exception):
    pass
