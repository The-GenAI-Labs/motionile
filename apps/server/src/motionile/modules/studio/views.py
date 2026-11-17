import json
from collections.abc import Sequence
from datetime import timedelta
from typing import Any, Final, Literal, cast

from motionile.core.storage.base import ObjectNotFoundError, Storage
from motionile.engine.audio.models import WordTiming
from motionile.engine.studio import AssetCatalog, AssetFacts, AssetKind, TimelineDocument
from motionile.modules.media import (
    studio_export_key,
    studio_imported_key,
    studio_original_key,
    studio_poster_key,
    studio_proxy_key,
    studio_thumbnails_key,
    studio_transcript_key,
    studio_waveform_key,
)
from motionile.modules.studio.domain import AssetSource, AssetStatus, ExportResolution, ExportStatus, TranscriptStatus
from motionile.modules.studio.models import StudioAsset, StudioExport, StudioProject
from motionile.modules.studio.ports import UrlSigner
from motionile.modules.studio.schemas import (
    AssetView,
    ExportCredentialsView,
    ExportView,
    ProjectSummaryView,
    ProjectView,
)

TRANSCRIPT_VERSION: Final = 1
WORD_FIELDS: Final = 3

type AspectValue = Literal["16:9", "9:16", "1:1"]
type KindValue = Literal["video", "audio", "image"]


def history_of(project: StudioProject) -> tuple[list[int], list[int]]:
    raw = project.history or {}
    undo = [int(item) for item in cast("list[Any]", raw.get("undo", []))]
    redo = [int(item) for item in cast("list[Any]", raw.get("redo", []))]
    return undo, redo


def document_of(project: StudioProject) -> TimelineDocument:
    return TimelineDocument.model_validate(project.document)


def asset_facts(asset: StudioAsset) -> AssetFacts:
    return AssetFacts(
        id=str(asset.id),
        kind=cast("AssetKind", asset.kind),
        duration_ms=asset.duration_ms,
        width=asset.width,
        height=asset.height,
        has_audio=asset.has_audio,
    )


def catalog_of(assets: Sequence[StudioAsset]) -> AssetCatalog:
    return {str(asset.id): asset_facts(asset) for asset in assets if asset.status == AssetStatus.READY.value}


def project_summary(project: StudioProject) -> ProjectSummaryView:
    return ProjectSummaryView(
        id=project.id,
        name=project.name,
        aspect=cast("AspectValue", project.aspect),
        fps=project.fps,
        duration_ms=project.duration_ms,
        version=project.version,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


async def asset_view(asset: StudioAsset, urls: UrlSigner, ttl: timedelta) -> AssetView:
    owner = asset.user_id
    ready = asset.status == AssetStatus.READY.value
    proxy_url = poster_url = thumbnails_url = waveform_url = None
    if ready and asset.proxy_extension is not None:
        proxy_url = await urls.signed_url(
            studio_proxy_key(owner, asset.project_id, asset.id, asset.proxy_extension), ttl, owner_user_id=owner
        )
    if ready and asset.kind == "video":
        poster_url = await urls.signed_url(
            studio_poster_key(owner, asset.project_id, asset.id), ttl, owner_user_id=owner
        )
    if ready and asset.thumbnail_count > 0:
        thumbnails_url = await urls.signed_url(
            studio_thumbnails_key(owner, asset.project_id, asset.id), ttl, owner_user_id=owner
        )
    if ready and asset.has_audio:
        waveform_url = await urls.signed_url(
            studio_waveform_key(owner, asset.project_id, asset.id), ttl, owner_user_id=owner
        )
    return AssetView(
        id=asset.id,
        kind=cast("KindValue", asset.kind),
        source=AssetSource(asset.source),
        status=AssetStatus(asset.status),
        label=asset.label,
        duration_ms=asset.duration_ms,
        width=asset.width,
        height=asset.height,
        has_audio=asset.has_audio,
        transcript=TranscriptStatus(asset.transcript_status),
        thumbnail_count=asset.thumbnail_count,
        error_code=asset.error_code,
        proxy_url=proxy_url,
        poster_url=poster_url,
        thumbnails_url=thumbnails_url,
        waveform_url=waveform_url,
        created_at=asset.created_at,
        updated_at=asset.updated_at,
    )


async def project_view(
    project: StudioProject,
    assets: Sequence[StudioAsset],
    urls: UrlSigner,
    ttl: timedelta,
    *,
    expires_at: Any,
) -> ProjectView:
    document = document_of(project)
    undo, redo = history_of(project)
    return ProjectView(
        id=project.id,
        name=document.name,
        aspect=document.aspect,
        fps=document.fps,
        width=document.width,
        height=document.height,
        duration_ms=document.duration_ms,
        version=project.version,
        document=document,
        assets=[await asset_view(asset, urls, ttl) for asset in assets],
        can_undo=bool(undo),
        can_redo=bool(redo),
        media_expires_at=expires_at,
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


async def export_view(export: StudioExport, urls: UrlSigner, ttl: timedelta) -> ExportView:
    video_url = None
    if export.status == ExportStatus.COMPLETED.value and export.delivered_at is not None:
        video_url = await urls.signed_url(
            studio_export_key(export.user_id, export.project_id, export.id), ttl, owner_user_id=export.user_id
        )
    return ExportView(
        id=export.id,
        project_id=export.project_id,
        project_version=export.project_version,
        status=ExportStatus(export.status),
        progress=export.progress,
        resolution=ExportResolution(export.resolution),
        width=export.width,
        height=export.height,
        duration_ms=export.duration_ms,
        credits_estimated=export.credits_estimated,
        credits_reserved=export.credits_reserved,
        credits_charged=export.credits_charged,
        ai_disclosure=cast("Literal['ai_assisted', 'realistic_synthetic'] | None", export.ai_disclosure),
        content_credentials=ExportCredentialsView(
            status=cast("Literal['unsigned', 'verified', 'failed']", export.c2pa_status),
            trust=cast("Literal['trusted', 'untrusted'] | None", export.c2pa_trust),
        ),
        video_url=video_url,
        error_code=export.error_code,
        error_message=export.error_message,
        created_at=export.created_at,
        updated_at=export.updated_at,
        completed_at=export.completed_at,
        delivered_at=export.delivered_at,
    )


def transcript_bytes(words: Sequence[WordTiming]) -> bytes:
    payload = {"version": TRANSCRIPT_VERSION, "words": [[word.start_ms, word.end_ms, word.text] for word in words]}
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode()


def parse_transcript(raw: bytes) -> list[WordTiming]:
    document = json.loads(raw)
    words: list[WordTiming] = []
    for item in cast("list[list[Any]]", document.get("words", [])):
        if len(item) == WORD_FIELDS:
            words.append(WordTiming(str(item[2]), int(item[0]), int(item[1])))
    return words


async def read_object(storage: Storage, key: str) -> bytes | None:
    try:
        return b"".join([chunk async for chunk in storage.get(key)])
    except ObjectNotFoundError:
        return None


def source_key(asset: StudioAsset) -> str:
    if asset.source == AssetSource.MOTIONILE_JOB.value:
        return studio_imported_key(asset.user_id, asset.project_id, asset.id, asset.original_extension)
    return studio_original_key(asset.user_id, asset.project_id, asset.id, asset.original_extension)


async def load_transcripts(storage: Storage, assets: Sequence[StudioAsset]) -> dict[str, list[WordTiming]]:
    transcripts: dict[str, list[WordTiming]] = {}
    for asset in assets:
        if asset.status != AssetStatus.READY.value or asset.transcript_status != TranscriptStatus.READY.value:
            continue
        raw = await read_object(storage, studio_transcript_key(asset.user_id, asset.project_id, asset.id))
        if raw is not None:
            transcripts[str(asset.id)] = parse_transcript(raw)
    return transcripts
