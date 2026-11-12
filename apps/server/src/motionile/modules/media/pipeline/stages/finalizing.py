import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final
from uuid import UUID

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from motionile.core.config import Settings
from motionile.engine.audio.narration_models import NarrationDocument
from motionile.engine.audio.subtitles import render_srt, render_webvtt
from motionile.engine.provenance.c2pa_sign import IngredientFile, ProvenanceError
from motionile.engine.provenance.types import AiDisclosure
from motionile.engine.render.models import Aspect
from motionile.engine.render.thumbnails import PosterFiles
from motionile.modules.media.assets import AssetSpec, AssetView
from motionile.modules.media.domain import AssetKind, RenderFailureCode, RenderStage
from motionile.modules.media.keys import poster_key, rendition_key, subtitles_key
from motionile.modules.media.pipeline.captions import narration_cues
from motionile.modules.media.pipeline.context import PipelineDeps, RenderRun, StageResult
from motionile.modules.media.pipeline.failures import RenderFailedError
from motionile.modules.media.pipeline.ports import PosterJob
from motionile.modules.media.pipeline.stages.encoding import video_key
from motionile.modules.media.pipeline.workspace import file_chunks
from motionile.modules.media.provenance_signing import (
    ContentSigner,
    ProvenanceFailedError,
    SignedOutput,
    content_signer_for,
    expected_image,
    expected_video,
)
from motionile.modules.media.render_options import RenderOptions, SynthesizeNarration
from motionile.modules.media.render_repository import NewRendition
from motionile.modules.media.renditions import (
    ContentCredentials,
    IngredientSource,
    apply_credentials,
    music_ingredient,
    render_disclosure,
    scene_media_ingredients,
)

VIDEO_TYPE = "video/mp4"
WEBP_TYPE = "image/webp"
JPEG_TYPE = "image/jpeg"
VTT_TYPE = "text/vtt"
SRT_TYPE = "application/x-subrip"
JSON_TYPE = "application/json"
MS_PER_SECOND = 1000
SIGNED_CHECKPOINT: Final = "signed"
INGREDIENT_EXTENSIONS: Final = {
    "video/mp4": "mp4",
    "audio/mp4": "m4a",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
}
PROVENANCE_MESSAGE: Final = "The content credentials could not be signed or verified."

logger = structlog.get_logger(__name__)

type SignerFactory = Callable[[Settings], ContentSigner | None]
type SceneIngredientLoader = Callable[[AsyncSession, UUID, Sequence[UUID]], Awaitable[list[IngredientSource]]]


@dataclass(frozen=True)
class SignedAspect:
    video_key: str
    manifest_sha256: bytes
    certificate_serial: str
    credentials: ContentCredentials

    def checkpoint(self) -> dict[str, str]:
        return {
            "key": self.video_key,
            "manifestSha256": self.manifest_sha256.hex(),
            "certSerial": self.certificate_serial,
        }


@dataclass(frozen=True)
class FinishedAspect:
    aspect: Aspect
    video: Path
    posters: PosterFiles
    duration_ms: int
    signed: SignedAspect | None = None


@dataclass(frozen=True)
class Provenance:
    signer: ContentSigner
    ingredients: tuple[IngredientFile, ...]
    disclosure: AiDisclosure


def uses_cloned_voice(options: RenderOptions) -> bool:
    narration = options.narration
    return isinstance(narration, SynthesizeNarration) and narration.voice.cloned


def scene_asset_ids(options: RenderOptions) -> list[UUID]:
    return list(dict.fromkeys(reference.asset_id for reference in options.assets))


def video_duration_ms(frames: int, fps: int) -> int:
    return round(frames * MS_PER_SECOND / fps)


def sidecar_payload(video: SignedOutput, webp: SignedOutput, jpeg: SignedOutput, signed_at: datetime) -> bytes:
    return json.dumps(
        {
            "video": video.manifest_sha256.hex(),
            "webp": webp.manifest_sha256.hex(),
            "jpeg": jpeg.manifest_sha256.hex(),
            "signedAt": signed_at.isoformat(),
        }
    ).encode()


@dataclass(frozen=True)
class Sidecar:
    video: bytes
    webp: bytes
    jpeg: bytes
    signed_at: datetime


def read_sidecar(raw: bytes) -> Sidecar | None:
    try:
        payload: Mapping[str, Any] = json.loads(raw)
        return Sidecar(
            bytes.fromhex(str(payload["video"])),
            bytes.fromhex(str(payload["webp"])),
            bytes.fromhex(str(payload["jpeg"])),
            datetime.fromisoformat(str(payload["signedAt"])),
        )
    except (ValueError, KeyError, TypeError):
        return None


class FinalizingStage:
    stage = RenderStage.FINALIZING

    def __init__(
        self,
        deps: PipelineDeps,
        signer_for: SignerFactory = content_signer_for,
        scene_ingredients: SceneIngredientLoader = scene_media_ingredients,
    ) -> None:
        self._deps = deps
        self._signer_for = signer_for
        self._scene_ingredients = scene_ingredients

    async def execute(self, run: RenderRun) -> StageResult:
        narration = await run.load_narration()
        toolchain = run.toolchain
        fps = run.options.fps
        provenance = await self._provenance(run)
        finished: list[FinishedAspect] = []
        for position, aspect in enumerate(run.options.engine_aspects):
            await run.checkpoint()
            plan = toolchain.plan_segments(narration, aspect, run.workspace.path("segments"))
            video = await run.workspace.fetch(
                video_key(run, aspect), run.workspace.path("video", f"{aspect.label}.mp4")
            )
            duration = video_duration_ms(plan.total_frames, fps)
            posters = await toolchain.posters(PosterJob(video, run.workspace.path("posters"), aspect, duration))
            item = FinishedAspect(aspect, video, posters, duration)
            if provenance is not None:
                item = await self._signed(run, provenance, item)
            finished.append(item)
            await run.progress.update(RenderStage.FINALIZING, (position + 1) / (len(run.options.aspects) + 1))
        subtitles = await self._subtitle_files(run, narration) if run.options.subtitles else None
        if provenance is not None:
            provenance.signer.report_certificate_expiry(self._deps.clock.now())

        async def commit(session: AsyncSession) -> dict[str, Any]:
            return await self._publish(session, run, finished, subtitles, narration.total_duration_ms)

        signed = {item.aspect.label: item.signed.checkpoint() for item in finished if item.signed is not None}
        data: dict[str, Any] = {SIGNED_CHECKPOINT: signed} if signed else {}
        return StageResult(keys={}, data=data, columns={"duration_ms": narration.total_duration_ms}, commit=commit)

    async def _provenance(self, run: RenderRun) -> Provenance | None:
        signer = self._signer_for(self._deps.settings)
        if signer is None:
            return None
        sources = await self.ingredient_sources_for(run.owner_id, run.options)
        files: list[IngredientFile] = []
        for source in sources:
            extension = INGREDIENT_EXTENSIONS[source.ingredient.media_type]
            path = await run.workspace.fetch(
                source.storage_key, run.workspace.path("ingredients", f"{source.ingredient.label}.{extension}")
            )
            files.append(IngredientFile(source.ingredient, path))
        return Provenance(signer, tuple(files), render_disclosure(sources, cloned_voice=uses_cloned_voice(run.options)))

    async def ingredient_sources_for(self, owner_id: UUID, options: RenderOptions) -> list[IngredientSource]:
        asset_ids = scene_asset_ids(options)
        if not asset_ids and options.music_track_id is None:
            return []
        sources: list[IngredientSource] = []
        async with self._deps.transaction() as session:
            if asset_ids:
                sources.extend(await self._scene_ingredients(session, owner_id, asset_ids))
            if options.music_track_id is not None:
                track = await self._deps.music.get(session, options.music_track_id)
                audio = await self._deps.assets.get(session, None, track.audio_asset_id)
                music = music_ingredient(track, audio)
                if music is not None:
                    sources.append(music)
        return sources

    async def _signed(self, run: RenderRun, provenance: Provenance, item: FinishedAspect) -> FinishedAspect:
        label = item.aspect.label
        workspace = run.workspace
        keys = (
            workspace.key("signed", f"{label}.mp4"),
            workspace.key("signed", f"poster-{label}.webp"),
            workspace.key("signed", f"poster-{label}.jpg"),
        )
        sidecar_key = workspace.key("signed", f"{label}.json")
        paths = (
            workspace.path("signed", f"{label}.mp4"),
            workspace.path("signed", f"poster-{label}.webp"),
            workspace.path("signed", f"poster-{label}.jpg"),
        )
        try:
            outputs = await self._reuse(run, provenance, keys, sidecar_key, paths)
            if outputs is None:
                outputs = await self._sign_aspect(run, provenance, item, keys, sidecar_key, paths)
        except (ProvenanceError, ProvenanceFailedError) as error:
            logger.warning("media.provenance_failed", render_id=str(run.render_id), error=type(error).__name__)
            raise RenderFailedError(RenderFailureCode.PROVENANCE_FAILED, PROVENANCE_MESSAGE) from None
        video, webp, jpeg, signed_at = outputs
        signed = SignedAspect(
            keys[0],
            video.manifest_sha256,
            video.certificate_serial,
            ContentCredentials(video.manifest_sha256, video.trust, signed_at),
        )
        return FinishedAspect(
            item.aspect, video.path, PosterFiles(webp=webp.path, jpeg=jpeg.path), item.duration_ms, signed
        )

    async def _sign_aspect(  # noqa: PLR0913, PLR0917
        self,
        run: RenderRun,
        provenance: Provenance,
        item: FinishedAspect,
        keys: tuple[str, str, str],
        sidecar_key: str,
        paths: tuple[Path, Path, Path],
    ) -> tuple[SignedOutput, SignedOutput, SignedOutput, datetime]:
        signer = provenance.signer
        aspect = item.aspect.value
        video = await signer.sign_video(
            item.video,
            paths[0],
            title=f"Motionile video {aspect}",
            ingredients=provenance.ingredients,
            disclosure=provenance.disclosure,
        )
        webp = await signer.sign_image(
            item.posters.webp, paths[1], WEBP_TYPE, title=f"Motionile poster {aspect}", disclosure=provenance.disclosure
        )
        jpeg = await signer.sign_image(
            item.posters.jpeg, paths[2], JPEG_TYPE, title=f"Motionile poster {aspect}", disclosure=provenance.disclosure
        )
        signed_at = self._deps.clock.now()
        for key, path, content_type in zip(keys, paths, (VIDEO_TYPE, WEBP_TYPE, JPEG_TYPE), strict=True):
            await run.workspace.put_file(key, path, content_type)
        await run.workspace.put_bytes(sidecar_key, sidecar_payload(video, webp, jpeg, signed_at), JSON_TYPE)
        return video, webp, jpeg, signed_at

    async def _reuse(
        self,
        run: RenderRun,
        provenance: Provenance,
        keys: tuple[str, str, str],
        sidecar_key: str,
        paths: tuple[Path, Path, Path],
    ) -> tuple[SignedOutput, SignedOutput, SignedOutput, datetime] | None:
        workspace = run.workspace
        if not await workspace.exists(sidecar_key):
            return None
        sidecar = read_sidecar(await workspace.get_bytes(sidecar_key))
        if sidecar is None:
            return None
        for key, path in zip(keys, paths, strict=True):
            await workspace.fetch(key, path)
        signer = provenance.signer
        disclosure = provenance.disclosure
        video = await signer.verify(
            paths[0],
            VIDEO_TYPE,
            expected_video(len(provenance.ingredients), disclosure),
            manifest_sha256=sidecar.video,
        )
        webp = await signer.verify(paths[1], WEBP_TYPE, expected_image(disclosure), manifest_sha256=sidecar.webp)
        jpeg = await signer.verify(paths[2], JPEG_TYPE, expected_image(disclosure), manifest_sha256=sidecar.jpeg)
        return video, webp, jpeg, sidecar.signed_at

    async def _subtitle_files(self, run: RenderRun, narration: NarrationDocument) -> tuple[Path, Path]:
        cues = narration_cues(narration)
        directory = run.workspace.path("subtitles")
        await asyncio.to_thread(directory.mkdir, parents=True, exist_ok=True)
        vtt, srt = directory / "subtitles.vtt", directory / "subtitles.srt"
        await asyncio.to_thread(vtt.write_bytes, render_webvtt(cues).encode("utf-8"))
        await asyncio.to_thread(srt.write_bytes, render_srt(cues).encode("utf-8"))
        return vtt, srt

    async def _publish(
        self,
        session: AsyncSession,
        run: RenderRun,
        finished: Sequence[FinishedAspect],
        subtitles: tuple[Path, Path] | None,
        narration_ms: int,
    ) -> dict[str, Any]:
        store = self._deps.store_factory(session)
        owner, render_id = run.owner_id, run.render_id
        for item in finished:
            label = item.aspect.value
            viewport = item.aspect.spec.viewport
            video = await self._store(
                session,
                item.video,
                AssetSpec(
                    key=rendition_key(owner, render_id, label),
                    kind=AssetKind.VIDEO,
                    content_type=VIDEO_TYPE,
                    duration_ms=item.duration_ms,
                    owner_user_id=owner,
                    width=viewport.width,
                    height=viewport.height,
                ),
            )
            webp = await self._store(
                session,
                item.posters.webp,
                AssetSpec(
                    key=poster_key(owner, render_id, label, "webp"),
                    kind=AssetKind.THUMBNAIL,
                    content_type=WEBP_TYPE,
                    owner_user_id=owner,
                    width=viewport.width,
                    height=viewport.height,
                ),
            )
            jpeg = await self._store(
                session,
                item.posters.jpeg,
                AssetSpec(
                    key=poster_key(owner, render_id, label, "jpg"),
                    kind=AssetKind.THUMBNAIL,
                    content_type=JPEG_TYPE,
                    owner_user_id=owner,
                    width=viewport.width,
                    height=viewport.height,
                ),
            )
            rendition = await store.add_rendition(
                NewRendition(
                    render_id=render_id,
                    aspect=label,
                    width=viewport.width,
                    height=viewport.height,
                    asset_id=video.id,
                    poster_webp_asset_id=webp.id,
                    poster_jpeg_asset_id=jpeg.id,
                    duration_ms=item.duration_ms,
                    burned_in_subtitles=run.options.burn_in_subtitles,
                )
            )
            if item.signed is not None:
                apply_credentials(rendition, item.signed.credentials)
        columns: dict[str, Any] = {"duration_ms": narration_ms}
        if subtitles is not None:
            for column, path, extension, content_type in (
                ("subtitles_vtt_asset_id", subtitles[0], "vtt", VTT_TYPE),
                ("subtitles_srt_asset_id", subtitles[1], "srt", SRT_TYPE),
            ):
                spec = AssetSpec(
                    key=subtitles_key(owner, render_id, extension),
                    kind=AssetKind.SUBTITLE,
                    content_type=content_type,
                    owner_user_id=owner,
                )
                columns[column] = (await self._store(session, path, spec)).id
        return columns

    async def _store(self, session: AsyncSession, path: Path, spec: AssetSpec) -> AssetView:
        return await self._deps.assets.store_chunks(session, file_chunks(path), spec)
